---
name: new-project
description: Use automatically when I start talking about a new build or project that has no folder in projects/ (a new drone, board, rocket stage, vehicle, class project). Creates the project folder and drafts the brief for me to approve.
---
1. Pick a short kebab-case slug. Run `python scripts/dispatch.py new <slug>` (use `py -3` or `python3` if `python` isn't found).
2. In `projects/<slug>/repo/`, run `git init` and make an empty first commit on `main`.
3. Draft `brief.md` and the first rows of `spec.md` from what I said. Mark every guess with "(assumed)". I own `brief.md`, so tell me it is a draft and ask me to confirm; don't rewrite it after that.
4. Propose 3 to 6 starter tasks in chat. Queue them only after I approve, using the queue-task skill.
