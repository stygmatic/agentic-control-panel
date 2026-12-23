---
name: queue-task
description: Use automatically whenever I describe work I want an AI model to do on a project, such as "build X", "write a script for Y", "have codex do Z", "send this to claude", "I need a spec/analysis/CAD script/firmware for...". Queues it in the project's tasks.md and starts it in the background.
---
1. Identify the project from context. If unclear, ask one short question; if it's a new project, use the new-project skill first.
2. Break the request into tasks that each fit one agent run (one clear deliverable, roughly under an hour of agent work).
3. Write one line per task to `projects/<slug>/tasks.md`: `- [ ] T-### | agent:<claude|codex|me|auto> | model:<optional> | type:<type> | dir:<dir> | Title | Detail`.
   - Put exact inputs in Detail: file paths, interface names, numbers with units, acceptance test.
   - Code with a testable output -> codex. Research, analysis, design review -> claude. A physical build, a purchase, or a decision only I can make -> me.
4. Never queue anything that buys, sends, or publishes. Make those `agent:me`.
5. Start the non-`me` tasks in the background: `python scripts/dispatch_bg.py <slug> <T-###>` (use `py -3` or `python3` if `python` isn't found). Don't wait for them.
6. Reply with the task lines you added and which agent got each one. If I said "just queue it", skip step 5.
