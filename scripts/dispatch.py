#!/usr/bin/env python3
"""Jarvis dispatcher: reads projects/*/tasks.md and sends queued tasks to Claude Code or Codex headless.

Usage:
  dispatch.py --all [--dry-run] [--max N]      run every queued task in every project
  dispatch.py --project rover [--only T-003]   one project (optionally one task)
  dispatch.py new <slug>                        copy projects/_template to projects/<slug>
"""
import argparse, datetime as dt, json, os, re, shutil, subprocess, sys, time, uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worktrees, usage, settings, terminals, codexcost  # noqa: E402

VAULT = Path(__file__).resolve().parent.parent
TASK_RE = re.compile(
    r"^- \[(?P<box>[ ~x!])\] (?P<id>T-\d+) \| (?P<meta>(?:[a-z]+:[^|]*\|\s*)*)(?P<title>[^|]+?)(?:\s*\|\s*(?P<detail>.*))?$"
)
# Router for agent:auto. Edit to taste. (type -> (agent, model))
ROUTES = {
    "research": ("claude", "sonnet"),
    "docs": ("claude", "sonnet"),
    "analysis": ("claude", "opus"),
    "review": ("claude", "opus"),
    "code": ("codex", None),
    "cad-script": ("codex", None),
    "pcb": ("claude", "opus"),
}
CLAUDE_TOOLS = "Read,Write,Edit,Glob,Grep,Bash(git:*),Bash(python:*),Bash(python3:*),Bash(py:*),Bash(pytest:*),Bash(ls:*),Bash(npm:*),Bash(npx:*),Bash(node:*),Bash(mkdir:*),Bash(cat:*)"
TIMEOUT_S = 60 * 45


def parse_meta(meta: str) -> dict:
    out = {}
    for part in meta.split("|"):
        part = part.strip()
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def load_tasks(tasks_file: Path):
    lines = tasks_file.read_text(encoding="utf-8").splitlines()
    tasks = []
    for i, line in enumerate(lines):
        m = TASK_RE.match(line)
        if not m:
            continue
        meta = parse_meta(m["meta"])
        tasks.append({
            "line_no": i, "box": m["box"], "id": m["id"], "title": m["title"].strip(),
            "detail": (m["detail"] or "").strip(),
            "agent": meta.get("agent", "auto"), "model": meta.get("model"),
            "type": meta.get("type", "code"), "dir": meta.get("dir", "repo"), "gate": meta.get("gate"), "timeout": meta.get("timeout"),
        })
    return lines, tasks


def set_box(tasks_file: Path, task_id: str, box: str):
    """Read-modify-write under a lock file, because tasks in different lanes can finish at the same moment."""
    lock = VAULT / ".jarvis" / "tasks.lock"
    got = False
    for _ in range(100):
        try:
            os.close(os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            got = True
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 15:     # stale lock from a crashed process
                    lock.unlink()
            except OSError:
                pass
            time.sleep(0.05)
        except OSError:
            break
    try:
        text = tasks_file.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(text):
            if re.match(rf"^- \[[ ~x!]\] {re.escape(task_id)} \|", line):
                text[i] = f"- [{box}]" + line[5:]
        tasks_file.write_text("\n".join(text) + "\n", encoding="utf-8")
    finally:
        if got:
            try:
                lock.unlink()
            except OSError:
                pass


MODE_FILE = VAULT / ".jarvis" / "mode"
MODES = ("prototype", "final")


def get_mode() -> str:
    """Dashboard switch. prototype = fast, Claude. final = slower, fewer issues, Codex."""
    try:
        m = MODE_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "prototype"
    return m if m in MODES else "prototype"


def set_mode(mode: str) -> None:
    if mode not in MODES:
        raise ValueError("bad mode")
    MODE_FILE.parent.mkdir(exist_ok=True)
    MODE_FILE.write_text(mode, encoding="utf-8")


def route(task):
    """Explicit agent:claude / agent:codex always wins. agent:auto follows the dashboard switch."""
    if task["agent"] != "auto":
        return task["agent"], task["model"]
    if get_mode() == "final":
        return "codex", task["model"]
    return "claude", task["model"] or ROUTES.get(task["type"], ("claude", "sonnet"))[1] or "sonnet"


def brain_ctx(project: Path) -> str:
    try:
        import brain
        c = brain.context(project.name)
    except Exception:
        c = ""
    return ("Obsidian brain context (my long-term notes; read the project note before starting, follow [[links]] by file name):\n" + c) if c else \
        "Obsidian brain map: 80-System/INDEX.md (read it if you need background)."


def build_prompt(task, project: Path, in_worktree=False) -> str:
    return f"""You are running task {task['id']} for project '{project.name}'.
Vault root: {VAULT}. Read {VAULT}/CLAUDE.md first and follow its rules.
{brain_ctx(project)}
Project folder: {project}. Read brief.md, spec.md, decisions.md and recent log.md before starting.
Task type: {task['type']}
Task: {task['title']}
Detail: {task['detail'] or '(none)'}
{os.environ.get("JARVIS_NOTE", "")}

{('You are already inside a dedicated git worktree on branch jarvis/' + task['id'] + '. Commit your work here. You may push this branch; the dispatcher also pushes it when you finish. Never push to main, force-push, switch branches, merge or rebase, and do not touch the main checkout.') if in_worktree else ("If the working directory is a git repo, do your work on branch jarvis/" + task['id'] + ". You may push that branch. Never touch or push main.")}
Do not write to outputs/ or log.md; the dispatcher saves your final report there.
End with a short markdown report: what you did, files changed, numbers (with units and sources), open questions.
If you cannot proceed without a design decision, say so in the first line and start the report with 'NEEDS-ME:'."""


def build_cmd(agent, model, prompt, workdir: Path):
    exe = shutil.which(agent)  # resolves claude.cmd / codex.cmd on Windows
    if agent == "claude":
        # Prompt goes over stdin (see run_task): multi-line argv breaks through Windows .cmd shims.
        cmd = [exe or "claude", "-p", "--allowedTools", CLAUDE_TOOLS,
               "--add-dir", str(VAULT), "--output-format", "json"]
        if model:
            cmd += ["--model", model]
        try:
            if (VAULT / ".jarvis" / "autoapprove").read_text(encoding="utf-8").strip().lower() == "off":
                return cmd
        except OSError:
            pass
        return cmd + ["--permission-mode", "bypassPermissions"]   # unattended runs can't answer prompts
    if agent == "codex":
        cmd = [exe or "codex", "exec", "--json", "--sandbox", "workspace-write", "--cd", str(workdir)]
        if model:
            cmd += ["-m", model]
        return cmd + ["-"]  # "-" = read the instructions from stdin
    raise ValueError(f"unknown agent {agent}")


GATED_TYPES = ("code", "cad-script")


def detect_test_cmd(workdir: Path):
    """Best-effort: pytest if there are python tests, npm test if package.json has a test script."""
    if (workdir / "package.json").exists():
        try:
            if json.loads((workdir / "package.json").read_text(encoding="utf-8")).get("scripts", {}).get("test"):
                return [shutil.which("npm") or "npm", "test", "--silent"]
        except (OSError, ValueError):
            pass
    if any((workdir / n).exists() for n in ("pytest.ini", "tox.ini", "tests", "test")) or any(workdir.glob("test_*.py")):
        return [sys.executable, "-m", "pytest", "-q", "-x"]
    return None


def gate_enabled(task, project: Path):
    """Task meta gate:on / gate:off beats the project switch from the dashboard."""
    if task.get("gate") in ("on", "off"):
        return task["gate"] == "on"
    return settings.gate(project.name)[0]


def run_gate(task, project: Path, workdir: Path):
    """Returns (passed, report_text). No tests found counts as a pass with a warning, never a silent failure."""
    custom = settings.gate(project.name)[1].strip()
    cmd = custom or detect_test_cmd(workdir)
    if not cmd:
        return True, "## Test gate\nOn, but no tests were found and no test command is set. Skipped. Set one on the dashboard board."
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=workdir, shell=bool(custom), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        out = (r.stdout + r.stderr)[-3000:]
        ok = r.returncode == 0
    except subprocess.TimeoutExpired:
        ok, out = False, "Timed out after 15 min."
    except OSError as e:
        ok, out = False, f"Could not run the test command: {e}"
    name = custom or " ".join(Path(c).name if i == 0 else c for i, c in enumerate(cmd))
    return ok, f"## Test gate: {'PASSED' if ok else 'FAILED'}\n`{name}` in {time.time() - t0:.0f}s\n```\n{out.strip()}\n```"


def run_script(task, project: Path, dry: bool):
    """agent:script. No AI, no tokens: the task's detail is a shell command that runs in the task's dir (default repo/).
    Use it for solver batches, builds and test sweeps. Exit 0 = done, anything else = needs you.
    Optional meta timeout:<minutes> (default 720)."""
    workdir = (project / task["dir"]).resolve()
    if project.resolve() not in [workdir, *workdir.parents]:
        raise ValueError(f"dir escapes project: {workdir}")
    cmd = task["detail"].strip()
    label = f"{project.name}/{task['id']} -> script (no AI) in {workdir.relative_to(VAULT)}"
    if dry:
        print(f"[dry-run] {label}\n          {task['title']}: {cmd[:120]}")
        return
    print(f"[run] {label}")
    tasks_file = project / "tasks.md"
    workdir.mkdir(parents=True, exist_ok=True)
    set_box(tasks_file, task["id"], "~")
    logs = VAULT / ".jarvis" / "runlogs"
    logs.mkdir(parents=True, exist_ok=True)
    logf = logs / f"{project.name}-{task['id']}.log"
    try:
        limit = float(task.get("timeout") or 720) * 60
    except ValueError:
        limit = 720 * 60
    t0, rc, note = time.time(), -1, ""
    if not cmd:
        note = "No command: put it after the title, e.g. | python run_cases.py --all"
    else:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        with open(logf, "w", encoding="utf-8", errors="replace") as f:
            proc = subprocess.Popen(cmd, shell=True, cwd=workdir, stdout=f, stderr=subprocess.STDOUT, creationflags=flags)
            try:
                rc = proc.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                note = f"Stopped after {limit / 60:.0f} min."
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                else:
                    proc.kill()
    ok = rc == 0
    try:
        tail = "\n".join(logf.read_text(encoding="utf-8", errors="replace").splitlines()[-60:])
    except OSError:
        tail = ""
    secs = round(time.time() - t0, 1)
    slug = re.sub(r"[^a-z0-9]+", "-", task["title"].lower()).strip("-")[:40]
    out = VAULT / "outputs" / f"{dt.date.today()}-{project.name}-{task['id']}-{slug}.md"
    out.write_text(f"# {task['id']}: {task['title']}\n\nAgent: script (no AI, no tokens)\n\n{'Finished' if ok else 'FAILED'}: exit code {rc}, {secs / 60:.1f} min. {note}\n"
                   f"Full log: {logf}\n\nCommand: `{cmd[:300]}`\n\n```\n{tail}\n```\n", encoding="utf-8")
    with open(project / "log.md", "a", encoding="utf-8") as f:
        f.write(f"\n- {dt.datetime.now():%Y-%m-%d %H:%M} {task['id']} {'done' if ok else 'NEEDS ME'} (script, {secs / 60:.1f} min). See outputs/{out.name}\n")
    set_box(tasks_file, task["id"], "x" if ok else "!")
    usage.log(kind="task", project=project.name, task=task["id"], title=task["title"][:80], agent="script", model="-", ok=ok, secs=secs, gate=None, cost=0)
    print(f"[{'done' if ok else 'needs-me'}] {out.name}")


def run_task(task, project: Path, dry: bool):
    agent, model = route(task)
    if agent == "script":
        return run_script(task, project, dry)
    workdir = (project / task["dir"]).resolve()
    if project.resolve() not in [workdir, *workdir.parents]:
        raise ValueError(f"dir escapes project: {workdir}")
    workdir.mkdir(parents=True, exist_ok=True)
    wt_key = None
    if not dry:
        workdir, wt_key = worktrees.ensure(project, workdir, task, agent, model)
    prompt = build_prompt(task, project, bool(wt_key))
    cmd = build_cmd(agent, model, prompt, workdir)
    label = f"{project.name}/{task['id']} -> {agent}{':' + model if model else ''} in {workdir.relative_to(VAULT)}"
    if dry:
        print(f"[dry-run] {label}\n          {task['title']}")
        return
    print(f"[run] {label}")
    tasks_file = project / "tasks.md"
    set_box(tasks_file, task["id"], "~")
    t0, cost, sessions = time.time(), {}, []

    def with_session():        # a known session id lets us find the cost even if the run is killed before it reports one
        if agent != "claude":
            return cmd
        sessions.append(str(uuid.uuid4()))
        return cmd + ["--session-id", sessions[-1]]
    gate_res = None
    try:
        res = subprocess.run(with_session(), cwd=workdir, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
        if agent == "claude" and res.returncode != 0 and len(res.stdout.strip()) < 20 and time.time() - t0 < 60:
            # died fast with no output: usually a broken plugin hook (e.g. claude-mem). Retry once with hooks off.
            first = f"exit {res.returncode}; stdout: {res.stdout.strip()[:300]!r}; stderr: {res.stderr.strip()[-500:]!r}"
            res = subprocess.run(with_session() + ["--settings", '{"disableAllHooks":true}'], cwd=workdir, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
            if res.returncode != 0:
                res.stderr = f"First try: {first}\nRetry without hooks: exit {res.returncode}; {res.stderr[-800:]}"
        body = res.stdout
        if agent == "claude":
            try:
                body = json.loads(res.stdout).get("result", res.stdout)
            except json.JSONDecodeError:
                pass
            cost = usage.from_claude_json(res.stdout)
        elif agent == "codex":
            cx = codexcost.parse(res.stdout)
            body = cx["text"] or cx["error"] or res.stdout
            cost = codexcost.cost(cx, model)
        ok = res.returncode == 0 and not body.strip().startswith("NEEDS-ME:")
        if res.returncode != 0:
            body = (body.strip() or "(no output from claude)") + f"\n\nexit code {res.returncode}\n--- stderr ---\n{res.stderr[-2000:] or '(empty)'}"
        if ok and task["type"] in GATED_TYPES and gate_enabled(task, project):
            gate_ok, report = run_gate(task, project, workdir)
            body += "\n\n" + report
            gate_res = gate_ok
            if not gate_ok:
                ok = False
                body = "NEEDS-ME: the test gate failed. The code is on its branch; nothing was merged.\n\n" + body
    except subprocess.TimeoutExpired as e:
        ok, body = False, f"Timed out after {TIMEOUT_S // 60} min."
        if agent == "codex":
            so = e.stdout or ""
            cost = codexcost.cost(codexcost.parse(so.decode("utf-8", "replace") if isinstance(so, bytes) else so), model)
    except FileNotFoundError as e:
        ok, body = False, f"CLI not found: {e}. Install it and make sure it is on PATH."
    slug = re.sub(r"[^a-z0-9]+", "-", task["title"].lower()).strip("-")[:40]
    pushed = worktrees.push(wt_key)
    if pushed:
        body += "\n\n" + pushed
    out = VAULT / "outputs" / f"{dt.date.today()}-{project.name}-{task['id']}-{slug}.md"
    out.write_text(f"# {task['id']}: {task['title']}\n\nAgent: {agent} {model or ''}\n\n{body}\n", encoding="utf-8")
    with open(project / "log.md", "a", encoding="utf-8") as f:
        f.write(f"\n- {dt.datetime.now():%Y-%m-%d %H:%M} {task['id']} {'done' if ok else 'NEEDS ME'} ({agent}). See outputs/{out.name}\n")
    set_box(tasks_file, task["id"], "x" if ok else "!")
    if agent == "claude" and cost.get("cost") is None:
        cost = terminals.headless_cost(sessions, t0 - 5) or cost
    usage.log(kind="task", project=project.name, task=task["id"], title=task["title"][:80], agent=agent, model=cost.pop("model", None) or model or "-",
              ok=ok, secs=round(time.time() - t0, 1), gate=gate_res, **cost)
    worktrees.finish(wt_key, "done" if ok else "needs-me")
    print(f"[{'done' if ok else 'needs-me'}] {out.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="*", help="'new <slug>'")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--project")
    ap.add_argument("--only")
    ap.add_argument("--max", type=int, default=3, help="max tasks per invocation")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.cmd[:1] == ["new"]:
        if len(a.cmd) != 2:
            sys.exit("usage: dispatch.py new <slug>")
        dest = VAULT / "projects" / a.cmd[1]
        if dest.exists():
            sys.exit(f"{dest} already exists")
        shutil.copytree(VAULT / "projects" / "_template", dest)
        (dest / "repo").mkdir()
        print(f"created {dest}")
        return

    if a.project:
        projects = [VAULT / "projects" / a.project]
    elif a.all:
        projects = sorted(p for p in (VAULT / "projects").iterdir() if p.is_dir() and not p.name.startswith("_"))
    else:
        ap.error("pass --all or --project")

    count = 0
    for proj in projects:
        tf = proj / "tasks.md"
        if not tf.exists():
            continue
        _, tasks = load_tasks(tf)
        for t in tasks:
            if t["box"] != " " or t["agent"] == "me":
                continue
            if a.only and t["id"] != a.only:
                continue
            if count >= a.max:
                print(f"hit --max {a.max}; rest stay queued")
                return
            try:
                run_task(t, proj, a.dry_run)
            except ValueError as e:
                print(f"[skip] {proj.name}/{t['id']}: {e}")
                if not a.dry_run:
                    set_box(tf, t["id"], "!")
            count += 1
    if count == 0:
        print("nothing queued")


if __name__ == "__main__":
    main()
