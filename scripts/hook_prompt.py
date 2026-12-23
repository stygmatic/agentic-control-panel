#!/usr/bin/env python3
"""UserPromptSubmit hook: nudge Claude toward the right skill from my wording. Hints only; never blocks."""
import json, re, sys

if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
try:
    prompt = json.load(sys.stdin).get("prompt", "")
except Exception:
    sys.exit(0)
p = prompt.lower()
RULES = [
    (r"\b(build|write|make|implement|design|draft|prototype)\b.*\b(script|firmware|code|spec|cad|pcb|model|analysis|report|test)\b|\b(have|get|send|give)\b.*\b(codex|claude)\b|\bqueue\b", "queue-task"),
    (r"\b(new project|start a new|starting a new|kick off a new)\b", "new-project"),
    (r"\b(what should i (work on|do)|my priorities|plan (my|the) day|plan today)\b", "plan-today"),
    (r"\b(how('s| is) .* (going|coming)|status of|what('s| is) blocked)\b", "status"),
    (r"\b(run the queue|dispatch|what('s| is) running|any results|did .* finish)\b", "run-queue"),
    (r"\b(sanity check|does this hold up|review (this|my)|is this right|check my (math|calc|design))\b", "design-review"),
    (r"\b(which|what) (motor|esc|sensor|mcu|battery|connector|material|part)\b|\boptions for\b|\bcompare (these )?parts\b", "research-part"),
    (r"\b(done for the day|wrapping up|signing off|goodnight|good night|calling it)\b", "close-day"),
    (r"\b(we('re| are) going with|decided|budget is|deadline (moved|is)|constraint)\b", "capture"),
    (r"\btriage\b|\bclear (my )?inbox\b", "triage"),
]
hits = [s for pat, s in RULES if re.search(pat, p)]
if hits:
    print("[Jarvis hint] This message likely calls for: " + ", ".join(dict.fromkeys(hits)) +
          ". Run those skills automatically per CLAUDE.md; don't ask me to type a command.")
