#!/usr/bin/env python3
"""Git worktree support for Jarvis.

Every dispatched task that runs inside a git repo gets its own worktree on branch jarvis/<task-id>, so parallel tasks never
collide and your main checkout is never touched. Each one is recorded in .jarvis/worktrees.json, and snapshot() reads live
git state (commits, changed files, dirty files) for the dashboard. Finished task branches are pushed to origin if the
repo has one. Jarvis never merges, force-pushes, pushes main or deletes a worktree.
Stdlib only.
"""
import json, os, re, subprocess, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent
REG = VAULT / ".jarvis" / "worktrees.json"
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
SEP = "\x1f"


def git(cwd, *args, timeout=20):
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=ENV)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def load():
    try:
        return json.loads(REG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save(reg):
    REG.parent.mkdir(exist_ok=True)
    tmp = REG.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=1), encoding="utf-8")
    tmp.replace(REG)


def ensure(project: Path, workdir: Path, task, agent, model):
    """Return (cwd_for_agent, registry_key or None). Falls back to workdir when there is no usable git repo."""
    top = git(workdir, "rev-parse", "--show-toplevel")
    if not top:
        return workdir, None
    top = Path(top).resolve()
    proj = project.resolve()
    if proj not in [top, *top.parents]:       # repo lives above the project (e.g. the vault itself): leave it alone
        return workdir, None
    base = git(top, "rev-parse", "--verify", "HEAD")
    if not base:                              # repo has no commits yet: a worktree needs one
        return workdir, None
    tid = task["id"]
    branch = f"jarvis/{tid}"
    wt = top.parent / f"{top.name}.worktrees" / tid
    if not wt.exists():
        wt.parent.mkdir(parents=True, exist_ok=True)
        if git(top, "worktree", "add", "-b", branch, str(wt), base) is None:
            if git(top, "worktree", "add", str(wt), branch) is None:   # branch left over from an earlier run
                return workdir, None
    key = f"{project.name}/{tid}"
    reg = load()
    reg[key] = {"project": project.name, "task": tid, "title": task["title"], "agent": agent, "model": model or "",
                "repo": top.relative_to(VAULT).as_posix(), "path": wt.relative_to(VAULT).as_posix(), "branch": branch,
                "base": base, "state": "running", "started": int(time.time()), "finished": None}
    save(reg)
    try:
        rel = workdir.resolve().relative_to(top)
    except ValueError:
        rel = Path(".")
    cwd = wt / rel
    cwd.mkdir(parents=True, exist_ok=True)
    return cwd, key


def finish(key, state):
    if not key:
        return
    reg = load()
    if key in reg:
        reg[key]["state"] = state
        reg[key]["finished"] = int(time.time())
        save(reg)


def push(key):
    """Push a finished task's own branch to origin. Returns a line for the report, or "" if there was nothing to push."""
    v = load().get(key) if key else None
    if not v or not v["branch"].startswith("jarvis/"):
        return ""
    cwd, ref = VAULT / v["path"], f"refs/heads/{v['branch']}"
    if git(cwd, "remote", "get-url", "origin") is None or (git(cwd, "rev-list", "--count", f"{v['base']}..{ref}") or "0") == "0":
        return ""
    try:
        r = subprocess.run(["git", "-C", str(cwd), "push", "-u", "origin", f"{ref}:{ref}"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180, env={**ENV, "GCM_INTERACTIVE": "never"})
        err = "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["unknown error"])[-1][:200]
    except (OSError, subprocess.TimeoutExpired) as e:
        err = type(e).__name__
    return f"Push of `{v['branch']}` to origin failed: {err}" if err else f"Pushed `{v['branch']}` to origin."


def _commits(cwd, rng, n=12):
    out = git(cwd, "log", f"-n{n}", f"--format=%h{SEP}%s{SEP}%cI", *rng)
    rows = []
    for line in (out or "").splitlines():
        p = line.split(SEP)
        if len(p) == 3:
            rows.append({"sha": p[0], "subject": p[1][:90], "date": p[2]})
    return rows


def find_repos():
    found = []
    root = VAULT / "projects"
    if not root.exists():
        return found
    for proj in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")):
        stack = [(proj, 0)]
        while stack:
            d, depth = stack.pop()
            if (d / ".git").is_dir():
                found.append((proj.name, d)); continue
            if depth < 3:
                try:
                    stack += [(c, depth + 1) for c in d.iterdir() if c.is_dir() and not c.name.startswith(".") and not c.name.endswith(".worktrees")]
                except OSError:
                    pass
    return found


def parse_list(out):
    blocks, cur = [], {}
    for line in (out or "").splitlines() + [""]:
        if not line.strip():
            if cur: blocks.append(cur); cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v
    return blocks


_HISTORY = {}      # (repo, base, head) -> commits, files, ahead: never changes for the same pair, so git runs once per new commit


def _history(repo, base, head):
    k = (str(repo), base, head)
    if k not in _HISTORY:
        names = git(repo, "diff", "--name-status", base, head)
        ahead = git(repo, "rev-list", "--count", f"{base}..{head}")
        val = (_commits(repo, [f"{base}..{head}"], 12),
               [{"s": ln.split("\t")[0][:1], "p": ln.split("\t", 1)[1]} for ln in (names or "").splitlines() if "\t" in ln][:30], int(ahead or 0))
        if names is None or ahead is None:     # git failed or timed out: try again next time
            return val
        _HISTORY[k] = val
    return _HISTORY[k]


def snapshot():
    reg = load()
    by_path = {v["path"]: (k, v) for k, v in reg.items()}
    repos, seen = [], set()
    for pname, repo in find_repos():
        blocks = parse_list(git(repo, "worktree", "list", "--porcelain"))
        if not blocks:
            continue
        main = blocks[0]
        trunk_branch = (main.get("branch") or "").replace("refs/heads/", "") or "HEAD"
        trunk = _commits(repo, [trunk_branch], 14)
        r = {"project": pname, "repo": repo.relative_to(VAULT).as_posix(), "trunk": trunk_branch, "trunk_commits": trunk[::-1], "worktrees": []}
        with ThreadPoolExecutor(4) as ex:      # the slow part: one `git status` per worktree
            stats = list(ex.map(lambda b: git(b["worktree"], "status", "--porcelain"), blocks[1:]))
        for b, stat in zip(blocks[1:], stats):
            wpath = Path(b["worktree"])
            try:
                rel = wpath.resolve().relative_to(VAULT).as_posix()
            except ValueError:
                rel = wpath.as_posix()
            key, meta = by_path.get(rel, (None, None))
            seen.add(key)
            branch = (b.get("branch") or "").replace("refs/heads/", "") or "(detached)"
            head = b.get("HEAD", "")
            base = (meta or {}).get("base") or git(repo, "merge-base", trunk_branch, head) or head
            commits, files, ahead = _history(repo, base, head)
            dirty = len([ln for ln in (stat or "").splitlines() if ln.strip()])
            r["worktrees"].append({
                "key": key, "task": (meta or {}).get("task") or branch.split("/")[-1], "title": (meta or {}).get("title", ""),
                "agent": (meta or {}).get("agent", "external"), "model": (meta or {}).get("model", ""),
                "state": (meta or {}).get("state", "external"), "branch": branch, "path": rel, "base": base[:7],
                "commits": commits[::-1], "ahead": ahead, "files": files, "dirty": dirty,
                "started": (meta or {}).get("started"), "finished": (meta or {}).get("finished"),
                "base_in_trunk": next((i for i, c in enumerate(trunk[::-1]) if base.startswith(c["sha"]) or c["sha"].startswith(base[:7])), None),
            })
        repos.append(r)
    gone = [{"key": k, **v, "state": "removed"} for k, v in reg.items() if k not in seen]
    return {"repos": repos, "removed": gone, "generated": int(time.time())}


if __name__ == "__main__":
    print(json.dumps(snapshot(), indent=1))
