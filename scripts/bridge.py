#!/usr/bin/env python3
"""Jarvis bridge: a tiny localhost server behind the dashboard.

Security model: binds 127.0.0.1 only, requires a random token (stored in .jarvis/token, mode 0600),
checks the Host header (blocks DNS rebinding) and the Origin header on POSTs (blocks cross-site requests).
No third-party dependencies.

Run:  python scripts/bridge.py   (Windows: py -3 scripts\bridge.py)        then open the URL it prints.
"""
import argparse, hmac, json, os, re, secrets, shutil, subprocess, sys, tempfile, threading, time, urllib.request, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatch  # noqa: E402
import brain, chatsync, worktrees, usage, router, settings, handoff, terminals  # noqa: E402

VAULT = dispatch.VAULT
STATE_DIR = VAULT / ".jarvis"
DASH = VAULT / "dashboard" / "index.html"
MAX_BODY = 10 * 1024 * 1024
# Windows: every child process (claude, git, python) opens a visible blank console unless told not to.
if os.name == "nt":
    _popen_init = subprocess.Popen.__init__

    def _quiet_popen(self, *a, **k):
        if not k.get("creationflags"):
            k["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        _popen_init(self, *a, **k)

    subprocess.Popen.__init__ = _quiet_popen

JOBS, JOBS_LOCK = {}, threading.Lock()
JOBS_FILE = STATE_DIR / "jobs.json"       # chats with Jarvis survive restarts and page reloads
MAX_JOBS = 200
WT_CACHE = {"t": 0, "data": {}}
WT_LOCK = threading.Lock()


def refresh_worktrees():
    """Rebuild the worktree snapshot, one at a time. Requests never wait for it: with many worktrees git is slow."""
    if not WT_LOCK.acquire(blocking=False):
        return
    try:
        WT_CACHE["data"] = worktrees.snapshot()
    finally:
        WT_CACHE["t"] = time.time()
        WT_LOCK.release()
ASK_TIMEOUT_S = 30 * 60

# What has to be running before the app opens the dashboard. The app's loading screen reads this from /api/startup.
STARTUP = {k: {"label": v, "state": "starting", "error": ""} for k, v in (
    ("sessions", "Counting your Claude Code sessions"), ("brain", "Mapping your notes"),
    ("chats", "Resuming chat sync"), ("awake", "Starting keep-awake"))}


def startup_step(key, fn):
    try:
        fn()
        STARTUP[key]["state"] = "ok"
    except Exception as e:
        STARTUP[key].update(state="failed", error=f"{type(e).__name__}: {e}"[:300])


def start_sessions():
    terminals.rows()
    if terminals._CACHE["error"]:
        raise RuntimeError(terminals._CACHE["error"])
    threading.Thread(target=terminals.watch, daemon=True).start()


def startup_status():
    st = [s["state"] for s in STARTUP.values()]
    return {"ready": all(s == "ok" for s in st), "failed": "failed" in st, "steps": list(STARTUP.values())}


def load_token() -> str:
    STATE_DIR.mkdir(exist_ok=True)
    tf = STATE_DIR / "token"
    if not tf.exists():
        tf.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        try:
            os.chmod(tf, 0o600)  # no-op on Windows; the file lives in your user profile folder tree
        except OSError:
            pass
    return tf.read_text(encoding="utf-8").strip()


def skills():
    out = []
    for f in sorted((VAULT / ".claude" / "skills").glob("*/SKILL.md")):
        m = re.search(r"^description:\s*(.+)$", f.read_text(encoding="utf-8"), re.M)
        out.append({"name": f.parent.name, "description": m[1].strip() if m else ""})
    return out


def state():
    projects = []
    for p in sorted((VAULT / "projects").iterdir()):
        if not p.is_dir() or p.name.startswith("_"):
            continue
        tf = p / "tasks.md"
        _, tasks = dispatch.load_tasks(tf) if tf.exists() else ([], [])
        on, cmd = settings.gate(p.name)
        projects.append({"name": p.name, "gate": {"on": on, "cmd": cmd}, "tasks": [
            {k: t[k] for k in ("id", "box", "title", "agent", "type", "model")} for t in tasks]})
    outs = sorted((VAULT / "outputs").glob("*.md"), key=lambda f: f.stat().st_mtime, reverse=True)[:10]
    d = VAULT / "briefs" / "directives.md"
    with JOBS_LOCK:
        jobs = sorted(JOBS.values(), key=lambda j: j["started"], reverse=True)[:15]
        jobs = [{k: v for k, v in j.items() if k != "result"} for j in jobs]
    return {
        "directives": d.read_text(encoding="utf-8").strip() if d.exists() else "",
        "projects": projects, "skills": skills(), "jobs": jobs, "mode": dispatch.get_mode(),
        "outputs": [{"name": f.name, "mtime": int(f.stat().st_mtime)} for f in outs],
        "review": len(chatsync.pending_review()),
    }


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48]


def _key(x):
    return re.sub(r"[^a-z0-9]", "", x.lower())


def projects_overview():
    """Every execution project (projects/<slug>) with recency, plus knowledge-only projects from the brain."""
    opened = settings.opened()
    out = []
    for p in sorted((VAULT / "projects").iterdir()):
        if not p.is_dir() or p.name.startswith("_"):
            continue
        times = [f.stat().st_mtime for f in (p / "tasks.md", p / "log.md", p / "brief.md") if f.exists()]
        tf = p / "tasks.md"
        _, tasks = dispatch.load_tasks(tf) if tf.exists() else ([], [])
        c = {" ": 0, "~": 0, "x": 0, "!": 0}
        for t in tasks:
            c[t["box"]] += 1
        brief = ""
        bf = p / "brief.md"
        if bf.exists():
            lines = [l.strip() for l in bf.read_text(encoding="utf-8", errors="replace").splitlines()]
            body = [l.lstrip(">- ").strip() for l in lines if l and not l.startswith(("#", "<!--"))]
            brief = (body[0] if body else "")[:140]
        on, cmd = settings.gate(p.name)
        out.append({"name": p.name, "activity": int(max(times, default=0)), "opened": opened.get(p.name, 0), "counts": c,
                    "brief": brief, "gate": {"on": on, "cmd": cmd}})
    keys = {_key(p["name"]) for p in out}
    brain = []
    gp = STATE_DIR / "brain-graph.json"
    try:
        g = json.loads(gp.read_text(encoding="utf-8"))
        for n in g["nodes"]:
            if n["kind"] == "project":
                k = _key(n["title"])
                has = any(k in kk or kk in k for kk in keys)
                brain.append({"title": n["title"], "id": n["id"], "summary": n.get("summary", ""), "has_exec": has, "status": n.get("status", "")})
    except (OSError, ValueError, KeyError):
        pass
    return {"projects": out, "brain": brain}


def project_jobs(name):
    with JOBS_LOCK:
        js = sorted((j for j in JOBS.values() if j.get("project") == name), key=lambda j: j["started"])
        return [{"id": j["id"], "text": j.get("text") or j["label"], "status": j["status"], "started": j["started"],
                 "preview": (j.get("result") or "").strip().replace("\n", " ")[:140]} for j in js][-40:]


def project_detail(name):
    p = VAULT / "projects" / name
    bf, lf = p / "brief.md", p / "log.md"
    log = lf.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-14:] if lf.exists() else []
    outs = sorted((f for f in (VAULT / "outputs").glob("*.md") if f"-{name}-" in f.name), key=lambda f: f.stat().st_mtime, reverse=True)[:8]
    note = ""
    try:
        note = (brain.context(name).splitlines() or [""])[0].replace("Brain note for this project: ", "").replace(". Read it first.", "")
    except Exception:
        pass
    tf = p / "tasks.md"
    _, tasks = dispatch.load_tasks(tf) if tf.exists() else ([], [])
    on, cmd = settings.gate(name)
    return {"name": name, "brief": bf.read_text(encoding="utf-8", errors="replace")[:2500] if bf.exists() else "", "log": log,
            "outputs": [f.name for f in outs], "brain_note": note, "gate": {"on": on, "cmd": cmd},
            "tasks": [{k: t[k] for k in ("id", "box", "title", "agent", "type", "model")} for t in tasks],
            "jobs": project_jobs(name)}


DEFAULT_FILES = {
    "brief.md": "# {name}\n\n> Goal, constraints and success criteria. You own this file; agents never rewrite it.\n\n## Goal\n\n## Constraints\n\n## Success criteria\n",
    "spec.md": "# {name}: spec\n\nRequirements, interfaces and key numbers (with units and sources).\n",
    "tasks.md": "# {name}: tasks\n\n<!-- one per line: - [ ] T-001 | agent:auto | type:code | dir:repo | Short imperative title -->\n",
    "decisions.md": "# {name}: decisions\n\nAppend-only. Date, decision, why, alternatives rejected.\n",
    "log.md": "# {name}: log\n\nAppend-only build and test log.\n",
    "bom.md": "# {name}: bill of materials\n\n| Part | Qty | Supplier | Cost | Status |\n|---|---|---|---|---|\n",
}


def ensure_project_files(dest, name):
    for fn, body in DEFAULT_FILES.items():
        f = dest / fn
        if not f.exists():
            f.write_text(body.format(name=name), encoding="utf-8")


def new_project(name):
    slug = _slug(name)
    if not slug:
        raise ValueError("Give the project a name.")
    dest = VAULT / "projects" / slug
    if dest.exists():
        raise ValueError(f"A project called {slug} already exists.")
    tpl = VAULT / "projects" / "_template"
    if tpl.is_dir() and any(tpl.iterdir()):
        shutil.copytree(tpl, dest)
    else:
        dest.mkdir(parents=True)
    ensure_project_files(dest, name)
    (dest / "repo").mkdir(exist_ok=True)
    settings.touch(slug)
    return slug


def persist_jobs():
    with JOBS_LOCK:
        snap = list(JOBS.values())
    try:
        tmp = JOBS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(snap), encoding="utf-8")
        tmp.replace(JOBS_FILE)
    except OSError:
        pass


def load_jobs():
    try:
        data = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    with JOBS_LOCK:
        for j in data if isinstance(data, list) else []:
            if not isinstance(j, dict) or "id" not in j:
                continue
            if j.get("status") == "running":      # the server stopped while it was running
                j.update(status="failed", ended=time.time(), result=(j.get("result") or "") + "Interrupted: Jarvis was restarted while this was running. Ask again.")
            JOBS[j["id"]] = j


def new_job(kind, label, tier=None, project="", text=""):
    jid = uuid.uuid4().hex[:8]
    with JOBS_LOCK:
        JOBS[jid] = {"id": jid, "kind": kind, "label": label[:120], "text": (text or label)[:4000], "project": project, "status": "running", "tier": tier,
                     "started": time.time(), "result": ""}
        for old in sorted(JOBS.values(), key=lambda j: j["started"])[:-MAX_JOBS]:
            JOBS.pop(old["id"], None)
    persist_jobs()
    return jid


def finish_job(jid, status, result):
    with JOBS_LOCK:
        if jid in JOBS:
            JOBS[jid].update(status=status, result=result[-20000:], ended=time.time())
    persist_jobs()


def _tool_summary(name, inp):
    if not isinstance(inp, dict):
        return name
    for k in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt"):
        if inp.get(k):
            return f"{name}: {str(inp[k]).strip().splitlines()[0][:140]}"
    return name


def keep_awake_loop():
    """Windows: while any Ask or queued task is running, tell Windows not to sleep. Releases when idle.
    Turn off by putting off in .jarvis/keepawake"""
    if os.name != "nt":
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    on = False
    while True:
        try:
            off = (STATE_DIR / "keepawake").read_text(encoding="utf-8").strip().lower() == "off"
        except OSError:
            off = False
        want = False
        if not off:
            with JOBS_LOCK:
                want = any(j.get("status") == "running" for j in JOBS.values())
            if not want:
                try:
                    want = any("- [~]" in f.read_text(encoding="utf-8", errors="ignore") for f in (VAULT / "projects").glob("*/tasks.md"))
                except OSError:
                    pass
        if want != on:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED if want else ES_CONTINUOUS)
            on = want
        time.sleep(30)


def auto_approve():
    """Headless runs can't answer permission prompts, so denied tools showed up as red errors. On by default.
    Turn off by putting the word off in .jarvis/autoapprove"""
    try:
        return (STATE_DIR / "autoapprove").read_text(encoding="utf-8").strip().lower() != "off"
    except OSError:
        return True


def job_event(jid, kind, text):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if j is not None:
            ev = j.setdefault("events", [])
            ev.append({"k": kind, "s": str(text)[:400], "t": round(time.time() - j["started"], 1)})
            del ev[:-120]


def run_ask(jid, text, project="", resume=""):
    """Tier 2 (Haiku, no tools) if it is a short generic question, else tier 3: headless Claude Code in the vault,
    streamed so the dashboard can show what it is doing, and resumable so you can send follow-ups."""
    t0 = time.time()
    if project and not resume:       # a chat inside a project starts from that project's folder and brain note
        try:
            ctx = brain.context(project)
        except Exception:
            ctx = ""
        text = (f"[Jarvis project: {project}. Its folder is projects/{project}. Read its brief.md, spec.md, tasks.md and log.md if they exist, "
                f"then the brain note below, before answering.]\n{ctx}\n\n{text}")
    if not project and not resume and router.wants_haiku(text):
        ans, info = router.haiku(text)
        if ans:
            u = usage.from_claude_json(info.get("raw", ""))
            usage.log(kind="ask", tier=2, agent="claude", model="haiku", project="-", ok=True, secs=round(time.time() - t0, 1), label=text[:80], **u)
            with JOBS_LOCK:
                if jid in JOBS:
                    JOBS[jid]["tier"] = 2
            return finish_job(jid, "done", ans)
        with JOBS_LOCK:
            if jid in JOBS:
                JOBS[jid]["tier"] = 3
    base = [shutil.which("claude") or "claude", "-p", "--output-format", "stream-json", "--verbose"]
    if resume:
        base += ["--resume", resume]
    if auto_approve():
        base += ["--permission-mode", "bypassPermissions"]
    final, err_tail, result_obj, sessions = "", [], {}, set()
    try:
        for attempt in (0, 1):
            cmd = base + (["--settings", '{"disableAllHooks":true}'] if attempt else [])
            proc = subprocess.Popen(cmd, cwd=VAULT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace")
            with JOBS_LOCK:
                if jid in JOBS:
                    JOBS[jid]["pid"] = proc.pid
            timer = threading.Timer(ASK_TIMEOUT_S, proc.kill)
            timer.start()
            try:
                proc.stdin.write(text)
                proc.stdin.close()
            except OSError:
                pass
            seen = 0
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    err_tail = (err_tail + [line])[-20:]
                    continue
                seen += 1
                ty = o.get("type")
                if o.get("session_id"):
                    sessions.add(str(o["session_id"]))
                    with JOBS_LOCK:
                        if jid in JOBS:
                            JOBS[jid]["session"] = str(o["session_id"])
                if ty == "assistant":
                    for blk in (o.get("message") or {}).get("content") or []:
                        bt = blk.get("type")
                        if bt == "text" and blk.get("text", "").strip():
                            job_event(jid, "text", blk["text"].strip())
                        elif bt == "thinking" and blk.get("thinking", "").strip():
                            job_event(jid, "think", blk["thinking"].strip())
                        elif bt == "tool_use":
                            job_event(jid, "tool", _tool_summary(blk.get("name", "tool"), blk.get("input")))
                elif ty == "user":
                    for blk in (o.get("message") or {}).get("content") or []:
                        if isinstance(blk, dict) and blk.get("type") == "tool_result" and blk.get("is_error"):
                            c = blk.get("content")
                            job_event(jid, "err", c if isinstance(c, str) else json.dumps(c)[:300])
                elif ty == "result":
                    result_obj = o
                    final = str(o.get("result") or "")
            proc.wait()
            timer.cancel()
            if result_obj or seen > 1 or time.time() - t0 > 60:
                break                      # got a real run; only retry a fast crash with no output (broken plugin hook)
        ok = bool(result_obj) and not result_obj.get("is_error") and proc.returncode == 0
        if not final:
            final = "Claude exited without an answer (exit code %s).\n%s" % (proc.returncode, "\n".join(err_tail[-8:]) or "(no output)")
        usage.log(kind="ask", tier=3, agent="claude", model="default", project=project or "-", ok=ok, secs=round(time.time() - t0, 1), label=text[:80],
                  **(terminals.headless_cost(sessions, t0) or usage.from_claude_json(json.dumps(result_obj))))
        with JOBS_LOCK:
            j = JOBS.get(jid)
            if j and j.get("events"):
                j["events"] = [e for e in j["events"] if e["k"] != "text"]   # the final answer replaces the streamed text
        finish_job(jid, "done" if ok else "failed", final)
    except FileNotFoundError:
        finish_job(jid, "failed", "`claude` CLI not found on PATH. Install Claude Code and log in.")


def run_dispatch(jid, args):
    try:
        res = subprocess.run([sys.executable, str(VAULT / "scripts" / "dispatch.py"), *args],
                             cwd=VAULT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=ASK_TIMEOUT_S)
        finish_job(jid, "done" if res.returncode == 0 else "failed", res.stdout + res.stderr)
    except subprocess.TimeoutExpired:
        finish_job(jid, "failed", "Timed out.")


# ---- shared teammate login (optional): one username + password, created by scripts/set_team_login.py ----
TEAM_FILE, TEAM_LOG = STATE_DIR / "team.json", STATE_DIR / "team.log"
SESSIONS, FAILS, SESSION_TTL = {}, {}, 12 * 3600
SESS_LOCK = threading.Lock()


def team_log(msg):
    try:
        with open(TEAM_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def team_login(user, pw, ip):
    """Returns (session_token, None) or (None, error). No database: the credential is a salted scrypt hash in one file."""
    import base64, hashlib
    try:
        cfg = json.loads(TEAM_FILE.read_text(encoding="utf-8"))
        salt, want = base64.b64decode(cfg["salt"]), base64.b64decode(cfg["hash"])
    except (OSError, ValueError, KeyError):
        return None, "Team login is not set up."
    now = time.time()
    with SESS_LOCK:
        recent = [t for t in FAILS.get(ip, []) if now - t < 900]
        if len(recent) >= 5:                           # 5 wrong tries per 15 minutes per address
            team_log(f"LOCKED {ip}")
            return None, "Too many attempts. Try again in 15 minutes."
    got = hashlib.scrypt(pw.encode("utf-8")[:200], salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    ok_user = hmac.compare_digest(user.encode("utf-8")[:100], str(cfg.get("user", "")).encode("utf-8"))
    ok_pw = hmac.compare_digest(got, want)
    if not (ok_user and ok_pw):
        with SESS_LOCK:
            FAILS[ip] = recent + [now]
        team_log(f"FAIL {ip} user={user[:30]!r}")
        time.sleep(1)
        return None, "Wrong username or password."
    tok = secrets.token_urlsafe(32)
    with SESS_LOCK:
        for k in [k for k, v in SESSIONS.items() if v < now]:
            SESSIONS.pop(k, None)
        SESSIONS[tok] = now + SESSION_TTL
        FAILS.pop(ip, None)
    team_log(f"LOGIN {ip}")
    return tok, None


def session_ok(tok):
    with SESS_LOCK:
        return bool(tok) and SESSIONS.get(tok, 0) > time.time()


class Handler(BaseHTTPRequestHandler):
    server_version = "Jarvis"
    token = ""
    allowed_hosts = set()

    def log_message(self, *a):  # quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        org = self.headers.get("Origin", "")
        if org.startswith("chrome-extension://") and urlparse(self.path).path.startswith("/api/chats/"):
            self.send_header("Access-Control-Allow-Origin", org)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; media-src 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def log_request(self, code="-", size="-"):
        """One line per request (no tokens) so a failing extension or page can be diagnosed: .jarvis/requests.log."""
        try:
            f = STATE_DIR / "requests.log"
            if f.exists() and f.stat().st_size > 200_000:
                f.write_text("", encoding="utf-8")
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%H:%M:%S')} {self.command} {urlparse(self.path).path} -> {code} host={self.headers.get('Host', '')} origin={self.headers.get('Origin', '-')}\n")
        except OSError:
            pass

    def _guard(self, post=False) -> bool:
        if self.headers.get("Host", "") not in self.allowed_hosts:
            self._send(403, {"error": "bad host"}); return False
        if post:
            origin = self.headers.get("Origin")
            ext_ok = origin and origin.startswith("chrome-extension://") and urlparse(self.path).path.startswith("/api/chats/")
            if origin and not ext_ok and urlparse(origin).netloc not in self.allowed_hosts:
                self._send(403, {"error": "bad origin"}); return False
        q = parse_qs(urlparse(self.path).query)
        tok = self.headers.get("X-Jarvis-Token") or (q.get("token") or [""])[0]
        if not (hmac.compare_digest(tok, self.token) or session_ok(tok)):
            self._send(401, {"error": "bad token"}); return False
        return True

    def do_OPTIONS(self):
        if self.headers.get("Host", "") not in self.allowed_hosts or not urlparse(self.path).path.startswith("/api/chats/"):
            return self._send(403, {"error": "no"})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", ""))
        self.send_header("Access-Control-Allow-Headers", "X-Jarvis-Token, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/icon.png", "/manifest.webmanifest") and self.headers.get("Host", "") in self.allowed_hosts:
            if path == "/":              # the page holds no data; every /api call still needs the token (the page asks for it)
                return self._send(200, DASH.read_bytes(), "text/html; charset=utf-8")
            if path == "/icon.png":      # public assets (no secrets): the phone needs them before it has a token
                return self._send(200, (DASH.parent / "icon.png").read_bytes(), "image/png")
            return self._send(200, json.dumps({"name": "Jarvis", "short_name": "Jarvis", "start_url": "/", "display": "standalone",
                                               "background_color": "#000000", "theme_color": "#000000",
                                               "icons": [{"src": "/icon.png", "sizes": "256x256", "type": "image/png"}]}).encode(),
                              "application/manifest+json")
        if not self._guard():
            return
        if path == "/api/worktrees":
            if time.time() - WT_CACHE["t"] > 15:
                threading.Thread(target=refresh_worktrees, daemon=True).start()
            self._send(200, WT_CACHE["data"] or {"repos": [], "removed": [], "loading": True})
        elif path == "/api/projects":
            self._send(200, projects_overview())
        elif path == "/api/project":
            nm = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", nm) or not (VAULT / "projects" / nm).is_dir():
                return self._send(404, {"error": "no such project"})
            self._send(200, project_detail(nm))
        elif path == "/api/startup":
            self._send(200, startup_status())
        elif path == "/api/usage":
            self._send(200, usage.summary())
        elif path == "/api/chats/known":
            self._send(200, {"known": chatsync.known(), "status": chatsync.status()})
        elif path == "/api/review":
            self._send(200, {"items": chatsync.pending_review(), "projects": chatsync.projects()})
        elif path == "/api/brain/graph":
            g = VAULT / ".jarvis" / "brain-graph.json"
            if not g.exists():
                brain.write_outputs(VAULT)
            self._send(200, g.read_bytes(), "application/json")
        elif path == "/api/brain/note":
            rel = (parse_qs(urlparse(self.path).query).get("path") or [""])[0]
            f = (VAULT / rel).resolve()
            if f.suffix == ".md" and VAULT.resolve() in f.parents and f.is_file() and not rel.startswith((".jarvis", ".obsidian")):
                self._send(200, {"path": rel, "text": f.read_text(encoding="utf-8", errors="replace")[:6000]})
            else:
                self._send(404, {"error": "no such note"})
        elif path == "/":
            self._send(200, DASH.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/state":
            self._send(200, state())
        elif path.startswith("/api/job/"):
            with JOBS_LOCK:
                j = JOBS.get(path.rsplit("/", 1)[1])
                j = dict(j) if j else None
                if j:
                    tid = j.get("thread") or j["id"]
                    j["thread"] = tid
                    j["turns"] = [{"id": x["id"], "text": x.get("text") or x["label"], "result": x.get("result", ""), "status": x["status"],
                                   "events": x.get("events", [])[-60:], "started": x["started"]}
                                  for x in sorted((x for x in JOBS.values() if (x.get("thread") or x["id"]) == tid), key=lambda x: x["started"])]
            self._send(200 if j else 404, j or {"error": "no such job"})
        elif path.startswith("/api/output/"):
            f = VAULT / "outputs" / Path(path.rsplit("/", 1)[1]).name  # basename only: no traversal
            self._send(200, f.read_bytes(), "text/plain; charset=utf-8") if f.is_file() else self._send(404, {"error": "no such output"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/login":            # the only POST that works without a token
            origin = self.headers.get("Origin")
            if self.headers.get("Host", "") not in self.allowed_hosts or (origin and urlparse(origin).netloc not in self.allowed_hosts):
                return self._send(403, {"error": "bad host"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2000 or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._send(400, {"error": "bad request"})
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
                user, pw = str(d.get("user", "")), str(d.get("password", ""))
            except (json.JSONDecodeError, AttributeError):
                return self._send(400, {"error": "bad json"})
            tok, err = team_login(user, pw, self.client_address[0])
            return self._send(200, {"token": tok}) if tok else self._send(401, {"error": err})
        if not self._guard(post=True):
            return
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(413, {"error": "too large"})
        body = self.rfile.read(n)
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._send(415, {"error": "json only"})
        try:
            data = json.loads(body or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "bad json"})
        if path == "/api/handoff":
            if data.get("job"):
                with JOBS_LOCK:
                    j = dict(JOBS.get(str(data["job"])) or {})
                if not j:
                    return self._send(404, {"error": "no such job"})
                f, sess = handoff.for_job(j)
            else:
                nm = str(data.get("project", ""))
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", nm) or not (VAULT / "projects" / nm).is_dir():
                    return self._send(404, {"error": "no such project"})
                d = project_detail(nm)
                f, sess = handoff.for_project(nm, d["tasks"], d["outputs"]), None
            ok, cmd = handoff.launch(f, sess)
            return self._send(200, {"launched": ok, "command": cmd, "file": f.name, "resumed": bool(sess)})
        if path == "/api/project/new":
            try:
                return self._send(200, {"slug": new_project(str(data.get("name", "")))})
            except (ValueError, OSError) as e:
                return self._send(400, {"error": str(e)})
        if path == "/api/settings":
            slug = str(data.get("project", ""))
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", slug) or not (VAULT / "projects" / slug).is_dir():
                return self._send(400, {"error": "unknown project"})
            if data.get("opened"):
                settings.touch(slug)
                return self._send(200, {"ok": True})
            return self._send(200, settings.set_gate(slug, data.get("on"), data.get("cmd")))
        if path == "/api/quit":
            self._send(200, {"ok": True})
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return
        text = str(data.get("text", "")).strip()[:4000]
        if path == "/api/ask" and text:
            t1 = None if data.get("thread") else router.tier1(text, state(), usage.summary())
            if t1:
                jid = new_job("ask", text, tier=1, project=str(data.get("project") or "")[:80], text=text)
                with JOBS_LOCK:
                    JOBS[jid]["thread"] = jid
                usage.log(kind="ask", tier=1, agent="local", model="-", project="-", ok=True, secs=0, cost=0, label=text[:80])
                finish_job(jid, "done", t1)
                return self._send(202, {"job": jid, "tier": 1})
            proj = str(data.get("project") or "")
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", proj) or not (VAULT / "projects" / proj).is_dir():
                proj = ""
            thread, resume = "", ""
            if data.get("thread"):          # follow-up: continue the same Claude Code session
                with JOBS_LOCK:
                    chain = [j for j in JOBS.values() if (j.get("thread") or j["id"]) == str(data["thread"])]
                chain.sort(key=lambda j: j["started"])
                if not chain:
                    return self._send(404, {"error": "That conversation is no longer available. Nothing was started."})
                if chain:
                    thread, proj = (chain[0].get("thread") or chain[0]["id"]), chain[0].get("project", "")
                    resume = next((j["session"] for j in reversed(chain) if j.get("session")), "")
                    if not resume:           # earlier turn had no session (quick answer): hand over the conversation as text
                        hist = "\n\n".join(f"User: {j.get('text') or j['label']}\nAssistant: {(j.get('result') or '')[:3000]}" for j in chain[-4:])
                        text = f"Earlier in this conversation:\n{hist}\n\nNew message from the user:\n{text}"
            jid = new_job("ask", str(data.get("text") or text)[:120], tier=3, project=proj, text=str(data.get("text") or text))
            with JOBS_LOCK:
                JOBS[jid]["thread"] = thread or jid
            threading.Thread(target=run_ask, args=(jid, text, proj, resume), daemon=True).start()
            return self._send(202, {"job": jid})
        if path == "/api/job/stop":
            with JOBS_LOCK:
                pid = (JOBS.get(str(data.get("job"))) or {}).get("pid")
            if pid:
                try:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
                    else:
                        os.kill(int(pid), 15)
                except OSError:
                    pass
            return self._send(200, {"ok": bool(pid)})
        if path == "/api/answer":      # answer a report's open questions: saved where every agent reads it
            rep = Path(str(data.get("report") or "")).name
            txt = str(data.get("text") or "").strip()[:6000]
            projs = sorted((q for q in (VAULT / "projects").iterdir() if q.is_dir() and not q.name.startswith("_")), key=lambda q: -len(q.name))
            proj = next((q for q in projs if f"-{q.name}-" in rep), None)
            if not txt or not proj:
                return self._send(400, {"error": "Couldn't tell which project this report belongs to, or the answer is empty."})
            with open(proj / "decisions.md", "a", encoding="utf-8") as f:
                f.write(f"\n## {time.strftime('%Y-%m-%d')} answer to {rep}\nOwner: {txt}\n")
            return self._send(200, {"ok": True, "project": proj.name})
        if path == "/api/chats/ingest":
            chats = data.get("chats")
            if not isinstance(chats, list):
                return self._send(400, {"error": "chats must be a list"})
            if data.get("project"):          # "everything in this claude.ai Project goes to this Jarvis project"
                try:
                    return self._send(200, chatsync.import_project(chats[:200], str(data["project"])))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            return self._send(200, chatsync.ingest(chats[:200]))
        if path == "/api/review/decide":
            try:
                chatsync.decide(str(data.get("uuid", "")), str(data.get("action", "")), data.get("project") or None, str(data.get("new_note") or "").strip() or None)
            except (KeyError, ValueError) as e:
                return self._send(400, {"error": str(e)})
            threading.Thread(target=brain.write_outputs, args=(VAULT,), daemon=True).start()
            return self._send(200, {"ok": True})
        if path == "/api/brain/reindex":
            return self._send(200, brain.write_outputs(VAULT)["stats"])
        if path == "/api/mode":
            m = str(data.get("mode", ""))
            if m not in dispatch.MODES:
                return self._send(400, {"error": "bad mode"})
            dispatch.set_mode(m)
            return self._send(200, {"mode": m})
        if path == "/api/capture" and text:
            with open(VAULT / "inbox.md", "a", encoding="utf-8") as f:
                f.write(f"- {text.replace(chr(10), ' ')}\n")
            return self._send(200, {"ok": True})
        if path == "/api/dispatch":
            proj, tid = str(data.get("project", "")), str(data.get("id", ""))
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", proj) or not re.fullmatch(r"T-\d+", tid):
                return self._send(400, {"error": "bad project or id"})
            if not (VAULT / "projects" / proj / "tasks.md").exists():
                return self._send(404, {"error": "no such project"})
            jid = new_job("dispatch", f"{proj}/{tid}")
            threading.Thread(target=run_dispatch, args=(jid, ["--project", proj, "--only", tid]), daemon=True).start()
            return self._send(202, {"job": jid})
        self._send(404, {"error": "not found"})


def extra_hosts():
    """Private names this PC is reachable under from your phone (e.g. mypc.tailnet.ts.net), one per line in .jarvis/hosts.txt.
    Jarvis still listens on 127.0.0.1 only; `tailscale serve` forwards your private tailnet to it."""
    try:
        names = [l.strip().lower() for l in (STATE_DIR / "hosts.txt").read_text(encoding="utf-8").splitlines()]
    except OSError:
        return set()
    ts_ip = r"100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}"        # Tailscale's private 100.64.0.0/10 range only
    return {n for n in names if re.fullmatch(r"[a-z0-9.-]{3,100}\.ts\.net", n) or re.fullmatch(ts_ip, n)}


def find_running(token, first):
    """Return the port of an already-running Jarvis bridge (same token), else None.
    All 11 ports are probed at the same time: Windows takes about a second to refuse each closed port, so one at a time cost ~10 s."""
    from concurrent.futures import ThreadPoolExecutor
    ports = list(range(first, first + 11))

    def probe(port):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/state", headers={"X-Jarvis-Token": token})
            with urllib.request.urlopen(req, timeout=1.5) as r:
                return r.status == 200
        except Exception:
            return False
    with ThreadPoolExecutor(len(ports)) as ex:
        hits = list(ex.map(probe, ports))
    return next((p for p, ok in zip(ports, hits) if ok), None)


def open_app(link):
    """Open the dashboard as its own app window (no tabs or address bar) using Edge/Chrome app mode."""
    cands = []
    if os.name == "nt":
        for env in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
            b = os.environ.get(env)
            if b:
                cands += [Path(b) / "Microsoft/Edge/Application/msedge.exe", Path(b) / "Google/Chrome/Application/chrome.exe"]
    else:
        cands = [Path(x) for x in filter(None, (shutil.which("microsoft-edge"), shutil.which("google-chrome"), shutil.which("chromium")))]
    prof = STATE_DIR / "app-profile"
    for exe in cands:
        if exe.exists():
            try:
                subprocess.Popen([str(exe), f"--app={link}", f"--user-data-dir={prof}", "--window-size=1400,900", "--no-first-run"])
                return
            except OSError:
                continue
    webbrowser.open(link)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open", action="store_true", help="open the dashboard in your browser")
    a = ap.parse_args()
    Handler.token = load_token()
    running = find_running(Handler.token, a.port)
    if running:            # already running: just open another window onto it
        link = f"http://127.0.0.1:{running}/?token={Handler.token}"
        print("Jarvis is already running. Opening it.", flush=True)
        if a.open:
            open_app(link)
        return
    load_jobs()
    startup_step("awake", lambda: threading.Thread(target=keep_awake_loop, daemon=True).start())
    startup_step("chats", chatsync.resume)
    threading.Thread(target=startup_step, args=("sessions", start_sessions), daemon=True).start()
    chatsync.ON_CHANGE = lambda: brain.write_outputs(VAULT)                              # refresh the brain whenever new notes are filed
    threading.Thread(target=startup_step, args=("brain", lambda: brain.write_outputs(VAULT)), daemon=True).start()    # fresh brain map and index on every start
    if os.name == "nt":
        ThreadingHTTPServer.allow_reuse_address = False   # Windows lets two servers share a port otherwise
    srv = None
    for port in range(a.port, a.port + 11):   # an old window may still hold 8765: use the next free port
        try:
            Handler.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", *extra_hosts()}
            srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)  # never 0.0.0.0
            break
        except OSError:
            continue
    if srv is None:
        sys.exit(f"Ports {a.port}-{a.port + 10} are all busy. Close old Jarvis windows and try again.")
    link = f"http://127.0.0.1:{port}/?token={Handler.token}"
    if port != a.port:
        print(f"Port {a.port} is busy (an old Jarvis window?). Using {port} instead.", flush=True)
    print(f"Jarvis bridge: {link}\n(Ctrl+C to stop)", flush=True)
    if a.open:
        threading.Timer(0.8, lambda: open_app(link)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
