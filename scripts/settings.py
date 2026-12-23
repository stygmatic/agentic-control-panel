"""Per-project switches, stored in .jarvis/settings.json. Today: the test gate."""
import json
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent
FILE = VAULT / ".jarvis" / "settings.json"


def load():
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def gate(slug):
    g = (load().get("test_gate") or {}).get(slug) or {}
    return bool(g.get("on")), str(g.get("cmd") or "")


def set_gate(slug, on=None, cmd=None):
    d = load()
    g = d.setdefault("test_gate", {}).setdefault(slug, {"on": False, "cmd": ""})
    if on is not None:
        g["on"] = bool(on)
    if cmd is not None:
        g["cmd"] = str(cmd)[:300]
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return g


def touch(slug):
    """Remember when a project was last opened (for the Recent list)."""
    import time
    d = load()
    d.setdefault("opened", {})[slug] = int(time.time())
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")


def opened():
    return load().get("opened") or {}
