"""Cost and time log. One JSON line per run in .jarvis/usage.jsonl; interactive terminals are added by terminals.py."""
import datetime as dt, json, threading
from pathlib import Path

import terminals

VAULT = Path(__file__).resolve().parent.parent
LOG = VAULT / ".jarvis" / "usage.jsonl"
_LOCK = threading.Lock()


def log(**kw):
    kw["ts"] = dt.datetime.now().isoformat(timespec="seconds")
    try:
        LOG.parent.mkdir(exist_ok=True)
        with _LOCK, open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except OSError:
        pass


def from_claude_json(stdout):
    """Pull cost and tokens out of `claude -p --output-format json`; empty dict if not parseable."""
    try:
        j = json.loads(stdout)
    except (ValueError, TypeError):
        return {}
    u = j.get("usage") or {}
    return {"cost": j.get("total_cost_usd"),
            "tok_in": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
            "tok_out": u.get("output_tokens") or 0}


def read():
    rows = []
    try:
        for line in LOG.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return rows


def _agg(rows):
    return {"runs": len(rows), "cost": round(sum(r.get("cost") or 0 for r in rows), 4),
            "secs": round(sum(r.get("secs") or 0 for r in rows), 1),
            "tok_in": sum(r.get("tok_in") or 0 for r in rows), "tok_out": sum(r.get("tok_out") or 0 for r in rows),
            "failed": sum(1 for r in rows if r.get("ok") is False)}


def summary():
    rows = sorted(read() + terminals.rows(), key=lambda r: r.get("ts", ""))
    now = dt.datetime.now()
    def since(days):
        cut = (now - dt.timedelta(days=days)).isoformat(timespec="seconds")
        return [r for r in rows if r.get("ts", "") >= cut]
    today = [r for r in rows if r.get("ts", "")[:10] == now.date().isoformat()]
    def group(key):
        g = {}
        for r in rows:
            g.setdefault(str(r.get(key) or "-"), []).append(r)
        return {k: _agg(v) for k, v in sorted(g.items(), key=lambda kv: -sum(x.get("cost") or 0 for x in kv[1]))}
    # tier-1 and tier-2 answers cost ~nothing: count them as "saved" full runs
    cheap = sum(1 for r in rows if r.get("kind") == "ask" and r.get("tier") in (1, 2))
    return {"today": _agg(today), "week": _agg(since(7)), "all": _agg(rows), "by_project": group("project"),
            "by_agent": group("agent"), "by_kind": group("kind"), "cheap_answers": cheap,
            "recent": rows[-60:][::-1]}
