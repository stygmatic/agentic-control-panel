---
name: run-queue
description: Use automatically when I say run, dispatch, start or kick off the queue or tasks, ask what's running or finished, or ask for results of a task. Runs queued tasks in the background and reports status and outputs.
---
1. To start work: `python scripts/dispatch_bg.py --all` (or `<slug>` / `<slug> <T-###>`; use `py -3` or `python3` if `python` isn't found). It detaches by itself, so don't wait for it.
2. To report status: read each `projects/*/tasks.md` and summarize counts of `[ ]` queued, `[~]` running, `[x]` done, `[!]` needs me.
3. For finished tasks, read the matching file in `outputs/` and give a 3-line summary plus the git branch name (`jarvis/T-###`) if code was written.
4. For `[!]` tasks, show the question the agent asked and wait for my answer. After I answer, append it to `decisions.md`, set the task back to `[ ]` with the answer added to Detail, and re-run it.
Never merge a branch for me.
