#!/usr/bin/env python3
"""Jarvis self-test. Runs on a temporary COPY of the vault, so it never touches your projects.
Uses stand-in claude/codex commands, so it costs nothing and needs no login.
Also reports (informational) which real tools are installed and whether their flags match.

Run:  python scripts/selftest.py        (Windows: py -3 scripts\\selftest.py)
"""
import http.client, json, os, py_compile, re, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

V = Path(__file__).resolve().parent.parent
PY = sys.executable
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not ok else ""))


def info(msg):
    print(f"[info] {msg}")


def run(args, cwd, env=None, inp=None, timeout=60):
    return subprocess.run(args, cwd=cwd, env=env, input=inp, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


FAKE = r'''
import json, os, pathlib, sys, time
name = sys.argv[1]
data = sys.stdin.read()
if name == "claude" and "DIENOCOST" in data:      # killed before reporting a cost: only the transcript knows
    sid = sys.argv[sys.argv.index("--session-id") + 1]
    d = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"], "projects", "x"); d.mkdir(parents=True, exist_ok=True)
    (d / (sid + ".jsonl")).write_text(json.dumps({"type": "assistant", "entrypoint": "sdk-cli", "sessionId": sid, "cwd": os.getcwd(),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": {"id": "m-" + sid, "model": "claude-opus-5-6", "usage": {"output_tokens": 1000}}}) + "\n")
    sys.exit(1)
if "COMMITME" in data:
    import subprocess
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "work"])
if name == "claude":
    print(json.dumps({"type": "result", "session_id": "sess-123", "total_cost_usd": 0.01, "usage": {"input_tokens": 10, "output_tokens": 5}, "result": f"fake claude OK lines={data.count(chr(10))+1} first={data.splitlines()[0][:40] if data else ''} unicode={'ünï' in data}"}))
else:
    tid = "0199aaaa-codex-thread"
    d = pathlib.Path(os.environ["CODEX_HOME"], "sessions", "2026", "12", "23"); d.mkdir(parents=True, exist_ok=True)
    def req(i, c, o, total): return {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": total},
        "last_token_usage": {"input_tokens": i, "cached_input_tokens": c, "output_tokens": o}}}}
    rows = [{"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}}, req(100000, 50000, 10000, 1), req(100000, 50000, 10000, 1), req(300000, 0, 0, 2)]
    (d / f"rollout-x-{tid}.jsonl").write_text("\n".join(map(json.dumps, rows)))
    assert "--json" in sys.argv
    print(json.dumps({"type": "thread.started", "thread_id": tid}))
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "NEEDS-ME: fake codex has a question" if "NEEDSME" in data else "fake codex finished"}}))
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}}))
'''


def make_fakes(bindir: Path):
    bindir.mkdir(parents=True, exist_ok=True)
    (bindir / "fake_cli.py").write_text(FAKE, encoding="utf-8")
    for n in ("claude", "codex"):
        if os.name == "nt":
            (bindir / f"{n}.cmd").write_text(f'@"{PY}" "%~dp0fake_cli.py" {n} %*\r\n', encoding="utf-8")
        else:
            p = bindir / n
            p.write_text(f'#!/bin/sh\nexec "{PY}" "{bindir}/fake_cli.py" {n} "$@"\n', encoding="utf-8")
            p.chmod(0o755)


def app_only(d, names):
    """Copy the app, not your content: real projects, notes and reports are slow to copy and get mixed up with the test's own."""
    skip = {".jarvis", "__pycache__", "node_modules", ".git", ".obsidian"}
    rel = Path(d).resolve()
    if rel == V.resolve():
        skip |= {n for n in names if re.match(r"\d\d-", n)}
    elif rel == (V / "projects").resolve():
        skip |= {n for n in names if n != "_template"}
    elif rel in [(V / x).resolve() for x in ("outputs", "briefs", "raw", "wiki")]:
        skip |= set(names)
    return skip & set(names)


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def http_req(port, method, path, token=None, host=None, origin=None, body=None, ctype=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": host or f"127.0.0.1:{port}"}
    if token is not None: h["X-Jarvis-Token"] = token
    if origin: h["Origin"] = origin
    if ctype: h["Content-Type"] = ctype
    c.request(method, path, body=body, headers=h)
    r = c.getresponse(); data = r.read(); c.close()
    return r.status, data


def main():
    print(f"Jarvis self-test | python {sys.version.split()[0]} | {sys.platform} | vault {V}\n")
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-selftest-"))
    proc = None
    try:
        vault = tmp / "jarvis"
        shutil.copytree(V, vault, ignore=app_only)
        bindir = tmp / "bin"; make_fakes(bindir)
        env = dict(os.environ); env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
        env["PYTHONIOENCODING"] = "utf-8"; env["JARVIS_NO_LAUNCH"] = "1"
        env["CODEX_HOME"] = str(tmp / "codex-home")
        env["CLAUDE_CONFIG_DIR"] = str(tmp / "claude-config")
        sd = tmp / "claude-config/projects/term"; sd.mkdir(parents=True)
        (sd / "term-1.jsonl").write_text("".join(json.dumps({"type": "assistant", "entrypoint": ep, "sessionId": "term-1", "cwd": str(tmp),
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": {"id": i, "model": "claude-opus-5-6", "usage": {"output_tokens": 50000}}}) + "\n"
            for i, ep in (("a", "cli"), ("a", "cli"), ("b", "sdk-cli"))), encoding="utf-8")

        # 1. files and syntax
        need = ["CLAUDE.md", "README.md", "inbox.md", ".claude/settings.json", "dashboard/index.html",
                "scripts/dispatch.py", "scripts/dispatch_bg.py", "scripts/bridge.py", "scripts/hook_session.py",
                "scripts/hook_prompt.py", "scripts/brain.py", "scripts/chatsync.py", "extension/claude-sync/manifest.json",
                "extension/claude-sync/content.js", "extension/claude-sync/background.js", "projects/_template/tasks.md", "Start Jarvis.bat", "Start Dashboard.bat"]
        missing = [f for f in need if not (V / f).exists()]
        check("required files present", not missing, str(missing))
        skills = sorted(p.parent.name for p in (V / ".claude/skills").glob("*/SKILL.md"))
        check("10 skills present", len(skills) == 10, str(skills))
        bad = [s for s in skills if not re.match(r"---\nname: " + re.escape(s) + r"\ndescription: Use automatically",
                                                 (V / ".claude/skills" / s / "SKILL.md").read_text(encoding="utf-8"))]
        check("skill frontmatter valid + auto-trigger wording", not bad, str(bad))
        for f in sorted((V / "scripts").glob("*.py")):
            try:
                py_compile.compile(str(f), cfile=str(tmp / (f.name + "c")), doraise=True); ok = True
            except py_compile.PyCompileError as e:
                ok = False; print(e)
            check(f"compiles: {f.name}", ok)
        try:
            st = json.loads((V / ".claude/settings.json").read_text(encoding="utf-8")); ok = "hooks" in st
        except Exception as e:
            ok = False
        check("settings.json valid with hooks", ok)

        # 2. hooks
        r = run([PY, "scripts/hook_session.py"], vault, env)
        check("SessionStart hook runs", r.returncode == 0 and "[Jarvis]" in r.stdout, r.stderr[-300:])
        r = run([PY, "scripts/hook_prompt.py"], vault, env, inp=json.dumps({"prompt": "have codex write a script for the IMU ünï log"}))
        check("UserPromptSubmit hook -> queue-task (unicode ok)", r.returncode == 0 and "queue-task" in r.stdout, r.stderr[-300:])
        r = run([PY, "scripts/hook_prompt.py"], vault, env, inp=json.dumps({"prompt": "what's the weather"}))
        check("hook silent on unrelated prompt", r.returncode == 0 and r.stdout.strip() == "")

        # 3. dispatcher
        r = run([PY, "scripts/dispatch.py", "new", "demo"], vault, env)
        check("dispatch.py new <slug>", r.returncode == 0 and (vault / "projects/demo/repo").is_dir(), r.stderr[-300:])
        tf = vault / "projects/demo/tasks.md"
        tf.write_text("# Tasks\n\n"
                      "- [ ] T-001 | agent:claude | model:sonnet | type:research | dir:. | Résumé ünï → test\n"
                      "- [ ] T-002 | agent:codex | type:code | dir:repo | Needs answer | NEEDSME please\n"
                      "- [ ] T-003 | agent:codex | type:code | dir:../../etc | Escape attempt\n"
                      "- [ ] T-004 | agent:me | type:analysis | dir:. | Mine\n"
                      "- [ ] T-005 | agent:auto | type:docs | dir:. | Auto routed\n", encoding="utf-8")
        r = run([PY, "scripts/dispatch.py", "--all", "--dry-run", "--max", "9"], vault, env)
        check("dry-run lists tasks, skips agent:me, blocks escape",
              "T-001 -> claude:sonnet" in r.stdout and "T-004" not in r.stdout and "T-005 -> claude:sonnet" in r.stdout
              and "[skip]" in r.stdout, r.stdout + r.stderr)
        r = run([PY, "scripts/dispatch.py", "--all", "--max", "9"], vault, env)
        text = tf.read_text(encoding="utf-8")
        boxes = dict(re.findall(r"- \[(.)\] (T-\d+)", text)[i][::-1] for i in range(5))
        check("claude task -> [x]", boxes.get("T-001") == "x", r.stdout + r.stderr)
        check("codex NEEDS-ME -> [!]", boxes.get("T-002") == "!", r.stdout + r.stderr)
        check("path escape -> [!]", boxes.get("T-003") == "!", r.stdout)
        check("agent:me untouched", boxes.get("T-004") == " ")
        outs = list((vault / "outputs").glob("*T-001*.md"))
        body = outs[0].read_text(encoding="utf-8") if outs else ""
        check("output saved, multi-line prompt arrived over stdin, unicode intact",
              "fake claude OK" in body and re.search(r"lines=([5-9]|\d\d)", body) and "unicode=True" in body and "Résumé" in body, body[:400])
        check("log.md appended", "T-001 done" in (vault / "projects/demo/log.md").read_text(encoding="utf-8"))

        # 3b. git worktree per task
        repo = vault / "projects/demo/repo"
        gitc = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        (repo / "a.txt").write_text("a", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(gitc + ["commit", "-qm", "init"], cwd=repo, check=True)
        subprocess.run(["git", "init", "-q", "--bare", str(tmp / "origin.git")], check=True)
        subprocess.run(["git", "remote", "add", "origin", str(tmp / "origin.git")], cwd=repo, check=True)
        tf.write_text("# Tasks\n\n- [ ] T-020 | agent:claude | type:code | dir:repo | Worktree task COMMITME\n", encoding="utf-8")
        r = run([PY, "scripts/dispatch.py", "--project", "demo"], vault, env)
        wt = vault / "projects/demo/repo.worktrees/T-020"
        br = subprocess.run(["git", "branch", "--show-current"], cwd=wt, capture_output=True, text=True).stdout.strip() if wt.is_dir() else ""
        check("worktree: task ran in own worktree on jarvis/T-020", br == "jarvis/T-020", r.stdout + r.stderr)
        heads = subprocess.run(["git", "branch", "--format=%(refname:short)"], cwd=tmp / "origin.git", capture_output=True, text=True).stdout.split()
        check("push: finished task branch is pushed, main is not", heads == ["jarvis/T-020"], str(heads) + r.stdout + r.stderr)
        check("worktree: main checkout untouched",
              subprocess.run(["git", "branch", "--show-current"], cwd=repo, capture_output=True, text=True).stdout.strip() == "main")
        try:
            reg = json.loads((vault / ".jarvis/worktrees.json").read_text(encoding="utf-8"))
        except Exception:
            reg = {}
        check("worktree: registry has the task", "T-020" in json.dumps(reg), str(reg)[:300])

        # 3c. per-project test gate
        (vault / ".jarvis").mkdir(exist_ok=True)
        gset = lambda on, cmd: (vault / ".jarvis/settings.json").write_text(json.dumps({"test_gate": {"demo": {"on": on, "cmd": cmd}}}), encoding="utf-8")
        boxof = lambda tid: re.search(r"- \[(.)\] " + tid, tf.read_text(encoding="utf-8")).group(1)
        gout = lambda tid: "".join(f.read_text(encoding="utf-8") for f in (vault / "outputs").glob(f"*{tid}*.md"))
        tf.write_text("# Tasks\n\n- [ ] T-030 | agent:claude | type:code | dir:repo | Gate fail\n", encoding="utf-8")
        gset(True, f'"{PY}" -c "import sys; sys.exit(1)"')
        run([PY, "scripts/dispatch.py", "--project", "demo"], vault, env)
        check("gate on + failing tests -> [!] with report", boxof("T-030") == "!" and "Test gate: FAILED" in gout("T-030") and "NEEDS-ME" in gout("T-030"), gout("T-030")[:300])
        tf.write_text("# Tasks\n\n- [ ] T-031 | agent:claude | type:code | dir:repo | Gate pass\n", encoding="utf-8")
        gset(True, f'"{PY}" -c "print(1)"')
        run([PY, "scripts/dispatch.py", "--project", "demo"], vault, env)
        check("gate on + passing tests -> [x]", boxof("T-031") == "x" and "Test gate: PASSED" in gout("T-031"), gout("T-031")[:300])
        tf.write_text("# Tasks\n\n- [ ] T-032 | agent:claude | type:code | gate:off | dir:repo | Gate off per task\n", encoding="utf-8")
        gset(True, f'"{PY}" -c "import sys; sys.exit(1)"')
        run([PY, "scripts/dispatch.py", "--project", "demo"], vault, env)
        check("task gate:off overrides project switch", boxof("T-032") == "x" and "Test gate" not in gout("T-032"))
        tf.write_text("# Tasks\n\n- [ ] T-033 | agent:claude | type:docs | dir:repo | Docs never gated\n", encoding="utf-8")
        run([PY, "scripts/dispatch.py", "--project", "demo"], vault, env)
        check("non-code tasks skip the gate", boxof("T-033") == "x" and "Test gate" not in gout("T-033"))
        gset(False, "")
        tf.write_text("# Tasks\n\n", encoding="utf-8")
        ul = [json.loads(x) for x in (vault / ".jarvis/usage.jsonl").read_text(encoding="utf-8").splitlines()]
        cx = [u for u in ul if u["agent"] == "codex"]
        check("usage log: Codex runs get model and cost (cached, long prompt, no double count)",
              bool(cx) and all(u.get("cost") == 1.405 and u["model"] == "gpt-6.2-sol" and u["tok_in"] == 400000 for u in cx), str(cx)[:300])
        check("usage log: task runs recorded with cost and time", len([u for u in ul if u["kind"] == "task"]) >= 4 and any(u.get("cost") == 0.01 and "secs" in u for u in ul), str(ul[-2:]))

        # 4. background launcher
        tf.write_text("- [ ] T-010 | agent:claude | type:docs | dir:. | Background one\n", encoding="utf-8")
        r = run([PY, "scripts/dispatch_bg.py", "demo", "T-010"], vault, env)
        check("dispatch_bg.py starts detached", r.returncode == 0 and "started pid" in r.stdout, r.stderr[-300:])
        done = False
        for _ in range(40):
            if "- [x] T-010" in tf.read_text(encoding="utf-8"): done = True; break
            time.sleep(0.5)
        check("background task finished", done, (vault / ".jarvis/dispatch.log").read_text(encoding="utf-8") if (vault / ".jarvis/dispatch.log").exists() else "no log")

        tf.write_text("- [ ] T-011 | agent:claude | type:docs | dir:. | DIENOCOST\n", encoding="utf-8")
        run([PY, "scripts/dispatch.py", "--project", "demo", "--only", "T-011"], vault, env)
        ul = [json.loads(x) for x in (vault / ".jarvis/usage.jsonl").read_text(encoding="utf-8").splitlines()]
        dead = [u for u in ul if u.get("task") == "T-011"]
        check("usage log: a run that died without reporting still gets its cost (both tries)", len(dead) == 1 and dead[0].get("cost") == 0.04, str(dead))

        # 5. bridge
        port = free_port()
        logf = open(tmp / "bridge.log", "w", encoding="utf-8")
        proc = subprocess.Popen([PY, "scripts/bridge.py", "--port", str(port)], cwd=vault, env=env, stdout=logf, stderr=logf)
        up = False
        for _ in range(40):
            try:
                http_req(port, "GET", "/api/state"); up = True; break
            except OSError:
                time.sleep(0.25)
        check("bridge starts on 127.0.0.1", up)
        if up:
            tok = (vault / ".jarvis/token").read_text(encoding="utf-8").strip()
            check("bridge: no token -> 401", http_req(port, "GET", "/api/state")[0] == 401)
            check("bridge: wrong token -> 401", http_req(port, "GET", "/api/state", token="nope")[0] == 401)
            check("bridge: bad Host -> 403", http_req(port, "GET", "/api/state", token=tok, host="evil.com")[0] == 403)
            s, d = http_req(port, "GET", "/api/state", token=tok)
            check("bridge: state ok + skills listed", s == 200 and len(json.loads(d)["skills"]) == 10)
            check("bridge: dashboard page served", http_req(port, "GET", f"/?token={tok}")[0] == 200)
            check("bridge: bad Origin POST -> 403", http_req(port, "POST", "/api/capture", token=tok, origin="http://evil.com",
                                                             body=b'{"text":"x"}', ctype="application/json")[0] == 403)
            check("bridge: output path traversal blocked", http_req(port, "GET", "/api/output/..%2F..%2FCLAUDE.md", token=tok)[0] == 404)
            s, d = http_req(port, "POST", "/api/capture", token=tok, body=json.dumps({"text": "capture ünï"}).encode("utf-8"), ctype="application/json")
            check("bridge: capture writes inbox (utf-8)", s == 200 and "capture ünï" in (vault / "inbox.md").read_text(encoding="utf-8"))
            s, d = http_req(port, "POST", "/api/ask", token=tok, body=json.dumps({"text": "what should I work on? ünï"}).encode("utf-8"), ctype="application/json")
            job = json.loads(d).get("job") if s == 202 else None
            res = None
            for _ in range(40):
                if job:
                    s2, d2 = http_req(port, "GET", f"/api/job/{job}", token=tok)
                    j = json.loads(d2)
                    if j["status"] != "running": res = j; break
                time.sleep(0.25)
            check("bridge: Ask -> headless claude -> result", bool(res) and res["status"] == "done" and "fake claude OK" in res["result"], str(res))

            # --- cheap-first routing, settings, usage ---
            J = lambda o: json.dumps(o).encode("utf-8")
            def ask_wait(text):
                s_, d_ = http_req(port, "POST", "/api/ask", token=tok, body=json.dumps({"text": text}).encode("utf-8"), ctype="application/json")
                jid = json.loads(d_)["job"]
                for _ in range(40):
                    j_ = json.loads(http_req(port, "GET", f"/api/job/{jid}", token=tok)[1])
                    if j_["status"] != "running": return s_, j_
                    time.sleep(0.25)
                return s_, j_
            s_, j_ = ask_wait("what's running?")
            check("router tier 1: queue question answered locally, no AI", s_ == 202 and j_["tier"] == 1 and j_["status"] == "done" and "fake claude" not in j_["result"], str(j_)[:200])
            s_, j_ = ask_wait("what build mode are we in?")
            check("router tier 1: mode question", j_["tier"] == 1 and "prototype" in j_["result"], str(j_)[:200])
            s_, j_ = ask_wait("what is a PID controller?")
            check("router tier 2: generic question -> Haiku", j_["tier"] == 2 and "fake claude OK" in j_["result"], str(j_)[:200])
            s_, j_ = ask_wait("write a script for my IMU log")
            check("router tier 3: work request -> full run", j_["tier"] == 3 and "fake claude OK" in j_["result"], str(j_)[:200])
            s_, d_ = http_req(port, "POST", "/api/settings", token=tok, body=J({"project": "demo", "on": True, "cmd": "pytest -q"}), ctype="application/json")
            s2, d2 = http_req(port, "GET", "/api/state", token=tok)
            g_ = [p_ for p_ in json.loads(d2)["projects"] if p_["name"] == "demo"][0]["gate"]
            check("settings: gate switch saved and shown in state", s_ == 200 and g_ == {"on": True, "cmd": "pytest -q"}, str(g_))
            s_, d_ = http_req(port, "POST", "/api/settings", token=tok, body=J({"project": "../etc", "on": True}), ctype="application/json")
            check("settings: bad project name rejected", s_ == 400)
            http_req(port, "POST", "/api/settings", token=tok, body=J({"project": "demo", "on": False, "cmd": ""}), ctype="application/json")
            s_, d_ = http_req(port, "POST", "/api/project/new", token=tok, body=J({"name": "Rover Firmware!"}), ctype="application/json")
            check("projects: create from the app (slugged, template copied)", s_ == 200 and json.loads(d_)["slug"] == "rover-firmware" and (vault / "projects/rover-firmware/tasks.md").exists(), d_[:120])
            s_, d_ = http_req(port, "POST", "/api/project/new", token=tok, body=J({"name": "Rover Firmware"}), ctype="application/json")
            check("projects: duplicate name rejected", s_ == 400)
            s_, d_ = http_req(port, "POST", "/api/project/new", token=tok, body=J({"name": "../../etc"}), ctype="application/json")
            check("projects: traversal name is slugged, stays inside projects/", s_ in (200, 400) and not (vault / "etc").exists())
            http_req(port, "POST", "/api/settings", token=tok, body=J({"project": "rover-firmware", "opened": True}), ctype="application/json")
            s_, d_ = http_req(port, "GET", "/api/projects", token=tok)
            pj = json.loads(d_)
            rf = [p_ for p_ in pj["projects"] if p_["name"] == "rover-firmware"]
            check("projects: list has recency + counts, opened is remembered", s_ == 200 and rf and rf[0]["opened"] > 0 and "counts" in rf[0], d_[:200])
            s_, d_ = http_req(port, "GET", "/api/project?name=rover-firmware", token=tok)
            check("projects: detail endpoint", s_ == 200 and json.loads(d_)["name"] == "rover-firmware")
            s_, d_ = http_req(port, "GET", "/api/project?name=..%2F..%2Fetc", token=tok)
            check("projects: detail rejects traversal", s_ == 404)
            # --- hand off to interactive Claude Code ---
            s_, j1 = ask_wait("what's running?")
            s_, d_ = http_req(port, "POST", "/api/handoff", token=tok, body=J({"job": j1["id"]}), ctype="application/json")
            h_ = json.loads(d_); hf = vault / ".jarvis/handoff" / h_["file"]
            check("handoff: tier-1 answer -> file with question + answer, prompt points at it", s_ == 200 and not h_["resumed"] and hf.exists()
                  and "what's running?" in hf.read_text(encoding="utf-8") and "Read .jarvis/handoff/" in h_["command"], d_[:200])
            s_, j3 = ask_wait("write a script for my IMU log")
            s_, d_ = http_req(port, "POST", "/api/handoff", token=tok, body=J({"job": j3["id"]}), ctype="application/json")
            h_ = json.loads(d_)
            check("handoff: full run resumes the real Claude Code session", h_["resumed"] and "--resume sess-123" in h_["command"], d_[:200])
            s_, d_ = http_req(port, "POST", "/api/handoff", token=tok, body=J({"project": "rover-firmware"}), ctype="application/json")
            h_ = json.loads(d_); hf = vault / ".jarvis/handoff" / h_["file"]
            check("handoff: project -> file with brain, tasks, reports", s_ == 200 and hf.exists() and "Handoff: project rover-firmware" in hf.read_text(encoding="utf-8"), d_[:200])
            check("handoff: bad job / bad project rejected",
                  http_req(port, "POST", "/api/handoff", token=tok, body=J({"job": "zzzz"}), ctype="application/json")[0] == 404 and
                  http_req(port, "POST", "/api/handoff", token=tok, body=J({"project": "../etc"}), ctype="application/json")[0] == 404)
            st_ = {}
            for _ in range(80):
                st_ = json.loads(http_req(port, "GET", "/api/startup", token=tok)[1])
                if st_.get("ready") or st_.get("failed"): break
                time.sleep(0.25)
            check("startup: every background part reports ok", st_.get("ready") is True and len(st_["steps"]) == 4, str(st_))
            check("startup: terminal sessions saved without opening Usage", (vault / ".jarvis/terminal-usage.db").exists())
            s_, d_ = http_req(port, "GET", "/api/usage", token=tok)
            check("usage endpoint: terminal sessions counted once", json.loads(d_)["by_kind"].get("terminal", {}).get("cost") == 1.0, d_[:300])
            u_ = json.loads(d_)
            check("usage endpoint: totals, tiers, recent list", s_ == 200 and u_["all"]["runs"] >= 6 and u_["cheap_answers"] >= 3 and u_["recent"], str(u_["all"]))

            # --- build mode switch, brain page, chat sync ---
            J = lambda o: json.dumps(o).encode("utf-8")
            s, d = http_req(port, "GET", "/api/state", token=tok)
            check("mode: defaults to prototype", json.loads(d).get("mode") == "prototype")
            check("mode: bad value rejected", http_req(port, "POST", "/api/mode", token=tok, body=J({"mode": "evil"}), ctype="application/json")[0] == 400)
            s, d = http_req(port, "POST", "/api/mode", token=tok, body=J({"mode": "final"}), ctype="application/json")
            check("mode: switch to final persists", s == 200 and (vault / ".jarvis/mode").read_text(encoding="utf-8") == "final")
            http_req(port, "POST", "/api/mode", token=tok, body=J({"mode": "prototype"}), ctype="application/json")
            s, d = http_req(port, "GET", "/api/brain/graph", token=tok)
            g = json.loads(d) if s == 200 else {}
            check("brain: graph endpoint returns nodes", s == 200 and g.get("stats", {}).get("notes", 0) > 0, str(d[:200]))
            check("brain: INDEX.md generated", (vault / "80-System/INDEX.md").exists())
            check("brain: note preview blocks traversal", http_req(port, "GET", "/api/brain/note?path=../../etc/passwd", token=tok)[0] == 404)
            ext = "chrome-extension://abcdefghijklmnop"
            check("sync: extension origin allowed on /api/chats only (with token)",
                  http_req(port, "GET", "/api/chats/known", token=tok, origin=ext)[0] == 200 and
                  http_req(port, "POST", "/api/capture", token=tok, origin=ext, body=J({"text": "x"}), ctype="application/json")[0] == 403 and
                  http_req(port, "GET", "/api/chats/known", origin=ext)[0] == 401)
            chat = {"uuid": "abcdef12-0000-0000-0000-000000000001", "title": "Selftest chat", "created_at": "2026-11-05T10:00:00Z",
                    "updated_at": "2026-11-05T10:00:00Z", "messages": [{"role": "user", "text": "hello"}]}
            s, d = http_req(port, "POST", "/api/chats/ingest", token=tok, origin=ext, body=J({"chats": [chat, {"uuid": "../evil"}]}), ctype="application/json")
            check("sync: ingest accepts valid chat, rejects bad uuid", s == 200 and json.loads(d)["new"] == 1, str(d))
            for _ in range(60):  # stand-in claude cannot return JSON -> chat must be HELD, never added or guessed
                s, d = http_req(port, "GET", "/api/review", token=tok)
                if json.loads(d).get("items"): break
                time.sleep(0.25)
            items = json.loads(d).get("items", [])
            check("sync: unclassifiable chat is held for review, not added", len(items) == 1 and not (vault / "80-Claude-Chats/synced").exists())
            s, d = http_req(port, "POST", "/api/review/decide", token=tok, body=J({"uuid": chat["uuid"], "action": "add", "project": ""}), ctype="application/json")
            check("sync: approving review item writes the note", s == 200 and len(list((vault / "80-Claude-Chats/synced").glob("*.md"))) == 1)
            check("sync: decided chat is known and not re-sent", json.loads(http_req(port, "GET", "/api/chats/known", token=tok)[1])["known"][chat["uuid"]]["d"] == "added")
    finally:
        if proc:
            proc.terminate()
            try: proc.wait(5)
            except Exception: proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    # 6. real tools (informational: not pass/fail)
    print()
    for tool in ("git", "claude", "codex"):
        p = shutil.which(tool)
        info(f"{tool}: {p or 'NOT FOUND'}")
    p = shutil.which("claude")
    if p:
        try:
            v = run([p, "--version"], V, timeout=30); info(f"claude --version -> {(v.stdout or v.stderr).strip()[:80]}")
            h = run([p, "--help"], V, timeout=30); t = h.stdout + h.stderr
            for flag in ("--allowedTools", "--output-format", "--add-dir", "--model", "-p"):
                info(f"claude flag {flag}: {'ok' if flag in t else 'NOT IN --help (dispatcher may need updating)'}")
            if "-p" not in t or "--print" not in t: pass
        except Exception as e:
            info(f"claude check failed: {e}")
    p = shutil.which("codex")
    if p:
        try:
            h = run([p, "exec", "--help"], V, timeout=30); t = h.stdout + h.stderr
            for flag in ("--sandbox", "--cd", "-m"):
                info(f"codex exec flag {flag}: {'ok' if flag in t else 'NOT IN --help (dispatcher may need updating)'}")
            info(f"codex exec reads stdin with '-': {'ok' if re.search(r'stdin|\\s-\\s', t) else 'not confirmed in --help'}")
        except Exception as e:
            info(f"codex check failed: {e}")

    failed = [n for n, ok in results if not ok]
    print(f"\n=== {len(results) - len(failed)}/{len(results)} checks passed ===")
    if failed:
        print("FAILED: " + "; ".join(failed))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
