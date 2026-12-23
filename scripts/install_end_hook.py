#!/usr/bin/env python3
"""Run once (you, not Claude): turns on automatic session notes by adding the SessionEnd hook to .claude/settings.json."""
import json
from pathlib import Path

p = Path(__file__).resolve().parent.parent / ".claude" / "settings.json"
s = json.loads(p.read_text(encoding="utf-8"))
cmd = ('(python "$CLAUDE_PROJECT_DIR/scripts/hook_end.py" || python3 "$CLAUDE_PROJECT_DIR/scripts/hook_end.py" '
       '|| py -3 "$CLAUDE_PROJECT_DIR/scripts/hook_end.py") 2>/dev/null')
s.setdefault("hooks", {})["SessionEnd"] = [{"hooks": [{"type": "command", "command": cmd}]}]
p.write_text(json.dumps(s, indent=2), encoding="utf-8")
print("Done: sessions will now save themselves to the brain when they end.")
