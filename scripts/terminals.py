"""Usage of interactive Claude Code terminals, read from the session files Claude Code writes (~/.claude/projects).

Only entrypoint "cli" counts: Jarvis's own `claude -p` runs are "sdk-cli" and already sit in usage.jsonl, so nothing is
counted twice. Only token counts, times, models and folders are kept, never chat text. Each message is stored once in
.jarvis/terminal-usage.db, so history survives after Claude Code deletes old session files. Costs are estimates at API
list prices (https://platform.claude.com/docs/en/about-claude/pricing, checked 2026-12-23), not what a plan bills.
"""
import collections, datetime as dt, json, os, sqlite3, threading, time
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent
DB = VAULT / ".jarvis" / "terminal-usage.db"
SESSIONS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
GAP = 300                 # a pause longer than this (seconds) is not counted as active time
_LOCK = threading.Lock()
_CACHE = {"t": 0.0, "rows": [], "error": None}

# model prefix: (input, cache read, output) in $ per million tokens. Cache writes are 1.25x (5 min) and 2x (1 h) input.
PRICES = {
    "claude-fable-5-2": (8, .20, 40), "claude-fable-5-1": (10, .25, 50), "claude-fable-5": (10, 1, 50),
    "claude-opus-5-6": (4, .20, 20), "claude-opus-5-5": (4, .20, 20), "claude-opus-5": (5, .50, 25),
    "claude-opus-4-8": (5, .50, 25), "claude-opus-4-7": (5, .50, 25), "claude-opus-4-6": (5, .50, 25), "claude-opus-4-5": (5, .50, 25),
    "claude-sonnet-5-6": (2, .10, 10), "claude-sonnet-5-5": (2, .10, 10), "claude-sonnet-5": (2, .20, 10),
    "claude-sonnet-4-6": (3, .30, 15), "claude-sonnet-4-5": (3, .30, 15),
    "claude-haiku-5-5": (.10, .01, .50), "claude-haiku-4-5": (1, .10, 5),
}


def price(model, speed, tin, w5, w1, cr, out, web):
    """Estimated dollars for one request, or None for a model with no known price."""
    key = next((k for k in sorted(PRICES, key=len, reverse=True) if model == k or model.startswith((k + "-2", k + "["))), None)
    if not key:
        return None
    pi, pr, po = PRICES[key]
    mult = 5 if key == "claude-haiku-5-5" and tin + w5 + w1 + cr > 100_000 else 1     # long prompts cost more on Haiku 5.5
    if speed == "fast":
        mult *= 2
    return mult * (tin * pi + w5 * pi * 1.25 + w1 * pi * 2 + cr * pr + out * po) / 1e6 + web * .01


def _project(cwd):
    p = Path(cwd or "")
    try:
        parts = p.relative_to(VAULT).parts
        return parts[1] if len(parts) > 1 and parts[0] == "projects" else "jarvis"
    except ValueError:
        return "home folder" if p == Path.home() else (p.name or "-")


def _record(line, entrypoint="cli"):
    try:
        d = json.loads(line)
        if d.get("type") != "assistant" or d.get("entrypoint") != entrypoint:
            return None
        m = d["message"]; u = m["usage"]; model = m.get("model") or ""
        if not m.get("id") or model == "<synthetic>":
            return None
        ts = dt.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
        cc = u.get("cache_creation") or {}
        w1 = cc.get("ephemeral_1h_input_tokens") or 0
        w5 = max(0, (u.get("cache_creation_input_tokens") or 0) - w1)
        return (m["id"], ts, d.get("sessionId") or "", _project(d.get("cwd")), model, u.get("speed") or "", u.get("input_tokens") or 0,
                w5, w1, u.get("cache_read_input_tokens") or 0, u.get("output_tokens") or 0,
                (u.get("server_tool_use") or {}).get("web_search_requests") or 0)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _scan(db):
    """Read only what was appended since last time. One message spans several lines and may be copied into resumed sessions."""
    db.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, pos INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS msgs(id TEXT PRIMARY KEY, ts REAL, session TEXT, project TEXT, model TEXT, speed TEXT, "
               "tin INTEGER, w5 INTEGER, w1 INTEGER, cr INTEGER, out INTEGER, web INTEGER)")
    pos = dict(db.execute("SELECT path, pos FROM files"))
    for f in SESSIONS.rglob("*.jsonl"):
        try:
            rel, size = f.relative_to(SESSIONS).as_posix(), f.stat().st_size
            start = pos.get(rel, 0)
            if size == start:
                continue
            if size < start:
                start = 0
            recs = []
            with open(f, "rb") as fh:
                fh.seek(start)
                for line in fh:
                    if not line.endswith(b"\n"):      # still being written: pick it up next time
                        break
                    start += len(line)
                    if b'"usage"' in line:
                        r = _record(line)
                        if r:
                            recs.append(r)
        except OSError:
            continue
        db.executemany("INSERT INTO msgs VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET out=max(out, excluded.out), "
                       "web=max(web, excluded.web)", recs)
        db.execute("INSERT OR REPLACE INTO files VALUES(?,?)", (rel, start))
    db.commit()


def _rows(db):
    groups = collections.defaultdict(list)
    for r in db.execute("SELECT session, ts, project, model, speed, tin, w5, w1, cr, out, web FROM msgs ORDER BY ts"):
        groups[(r[0], dt.datetime.fromtimestamp(r[1]).date())].append(r[1:])
    rows = []
    for (session, _), ms in groups.items():
        costs = [price(*m[2:]) for m in ms]
        times = [m[0] for m in ms]
        top = lambda i: collections.Counter(m[i] for m in ms).most_common(1)[0][0]
        known = [c for c in costs if c is not None]
        rows.append({"kind": "terminal", "agent": "terminal", "project": top(1), "model": top(2).replace("claude-", ""),
                     "title": f"{len(ms)} replies, session {session[:8]}", "ok": True, "cost": round(sum(known), 4) if known else None,
                     "secs": round(sum(b - a for a, b in zip(times, times[1:]) if b - a <= GAP), 1),
                     "tok_in": sum(m[4] + m[5] + m[6] + m[7] for m in ms), "tok_out": sum(m[8] for m in ms),
                     "ts": dt.datetime.fromtimestamp(times[-1]).isoformat(timespec="seconds")})
    return rows


def headless_cost(sessions, since=0.0):
    """Cost and tokens of Jarvis's own `claude -p` sessions, from their transcripts. Needed when a run was killed before it
    reported a cost, and for continued Ask threads, where Claude reports the running total of the whole thread.
    Only messages from `since` (epoch seconds) on are counted. Empty dict if there is no transcript."""
    msgs = {}
    for sid in filter(None, sessions):
        for f in [*SESSIONS.glob(f"*/{sid}.jsonl"), *SESSIONS.glob(f"*/{sid}/**/*.jsonl")]:
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        r = _record(line, "sdk-cli") if '"usage"' in line else None
                        if r and r[1] >= since and (r[0] not in msgs or r[10] >= msgs[r[0]][10]):
                            msgs[r[0]] = r
            except OSError:
                continue
    costs = [c for c in (price(*r[4:]) for r in msgs.values()) if c is not None]
    if not costs:
        return {}
    return {"cost": round(sum(costs), 6), "tok_in": sum(sum(r[6:10]) for r in msgs.values()),
            "tok_out": sum(r[10] for r in msgs.values()), "est": True}


def watch(every=60):
    """Runs for as long as the bridge does, so sessions are saved even if nobody opens the Usage page."""
    while True:
        time.sleep(every)
        rows()


def rows():
    """One row per terminal session per day, shaped like the rows in usage.jsonl."""
    with _LOCK:
        if time.time() - _CACHE["t"] > 5:
            try:
                DB.parent.mkdir(exist_ok=True)
                db = sqlite3.connect(DB, timeout=10)
                try:
                    _scan(db)
                    _CACHE["rows"], _CACHE["error"] = _rows(db), None
                finally:
                    db.close()
            except (sqlite3.Error, OSError) as e:
                _CACHE["error"] = f"{type(e).__name__}: {e}"      # keep showing the last good numbers
            _CACHE["t"] = time.time()
        return list(_CACHE["rows"])
