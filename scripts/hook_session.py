#!/usr/bin/env python3
"""SessionStart hook: print today's directives and the queue state so every session starts oriented."""
import re, sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

V = Path(__file__).resolve().parent.parent
out = ["[Jarvis] Engineering vault loaded. Use the skills automatically (see CLAUDE.md)."]
d = V / "briefs" / "directives.md"
if d.exists() and d.read_text(encoding="utf-8").strip():
    out.append("Today's directives:\n" + d.read_text(encoding="utf-8").strip())
else:
    out.append("No directives yet today: run the plan-today skill if this is the first session of the day.")
counts = {" ": 0, "~": 0, "x": 0, "!": 0}
waiting = []
for tf in sorted((V / "projects").glob("*/tasks.md")):
    if tf.parent.name.startswith("_"):
        continue
    for line in tf.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^- \[([ ~x!])\] (T-\d+)", line)
        if m:
            counts[m[1]] += 1
            if m[1] == "!":
                waiting.append(f"{tf.parent.name}/{m[2]}")
out.append(f"Queue: {counts[' ']} queued, {counts['~']} running, {counts['x']} done, {counts['!']} need me.")
if waiting:
    out.append("Needs me: " + ", ".join(waiting) + " (answer via run-queue skill).")
if (V / "inbox.md").read_text(encoding="utf-8").count("\n- ") > 0:
    out.append("inbox.md has captures: run the triage skill.")
out.append("Brain: read 80-System/INDEX.md for the map of my notes; each project's knowledge note is 20-Projects/<Name>/<Name>.md. Personal and school chats are deliberately left out of the index.")
print("\n".join(out))
