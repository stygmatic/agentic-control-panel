---
name: triage
description: Use automatically whenever inbox.md has new lines, when I dump several ideas or tasks in one message, or when I say "triage", "clear my inbox", "sort this out". Sorts captures into project tasks, decisions and wiki pages.
---
1. Read `inbox.md` and the list of folders in `projects/`.
2. For each captured line, decide: (a) a task for an existing project, (b) a decision or fact for that project, (c) a wiki fact, (d) a new project, (e) junk.
3. For (a), append a task line to that project's `tasks.md` using the format in CLAUDE.md (next free `T-###`). Pick `agent`: pure research or writing -> claude; code or scripts -> codex; anything needing my judgment or hands-on work -> me.
4. For (b) and (c), append to `decisions.md` or create/extend a `wiki/` page.
5. For (d), do not create the project yet. List it under "Proposed new projects" with a one-line brief and ask me once.
6. Remove handled lines from `inbox.md`. Print a short table: line -> where it went.
7. If any new task is dispatchable (agent is not `me`), start it with the run-queue skill's background command.
Never edit `brief.md`.
