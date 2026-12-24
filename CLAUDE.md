# Jarvis vault map (engineering edition)

You are my engineering chief of staff. This folder is the vault. Read this file first every session.

## Layout
- `inbox.md`: quick captures. Triage into projects with /triage.
- `projects/<slug>/`: one folder per project.
  - `brief.md`: goal, constraints, success criteria (I own this; never rewrite it).
  - `spec.md`: requirements, interfaces, key numbers with units and sources.
  - `tasks.md`: the task queue (format below). The dispatcher reads this.
  - `decisions.md`: append-only. Date, decision, why, alternatives rejected.
  - `log.md`: append-only build/test log.
  - `bom.md`: parts list (part, qty, supplier, cost, status).
  - `repo/`: the actual code, CAD exports, firmware, PCB files.
- `raw/`: immutable captures (datasheets, clipped pages, call notes). Never edit.
- `wiki/`: durable knowledge you maintain (parts, concepts, vendors). One concept per page, [[wikilinks]].
- `outputs/`: every deliverable from an agent run. New file each run: `YYYY-MM-DD-<task-id>-<slug>.md`.
- `briefs/`: daily plan and close-day notes.
- `.claude/skills/`: one SKILL.md per repeat job.

## Task format (tasks.md)
One task per line:
`- [ ] T-001 | agent:claude | model:opus | type:code | dir:repo | Short imperative title. Optional detail after a second pipe.`
- Status box: `[ ]` queued, `[~]` running, `[x]` done, `[!]` failed/needs me.
- `agent`: `claude`, `codex`, `me` (never dispatched), or `auto` (router decides).
- `model`: optional. Claude: opus, sonnet, haiku. Codex: whatever is configured.
- `type`: `code`, `research`, `cad-script`, `pcb`, `analysis`, `docs`, `review`.
- `dir`: working dir inside the project folder (default `repo`).

## Skills: use them automatically
I never type slash commands. Match what I say to a skill and run it without asking:
- I describe work to build, write, research or review -> `queue-task` (queues it and starts it in the background).
- New project that has no folder yet -> `new-project`.
- A fact, number, constraint or decision in passing -> `capture` (silent, one-line confirm).
- Several ideas dumped at once, or `inbox.md` has lines -> `triage`.
- "What should I work on" / first session of the day -> `plan-today`.
- "How is X going" -> `status`. "What's running / done" or "run the queue" -> `run-queue`.
- "Is this right?" / a design or calc I'm about to commit to -> `design-review`.
- Options for a part or component -> `research-part`.
- "Done for the day" -> `close-day`.
A conversation can trigger several skills (for example a decision plus a new task). Do all of them. Only ask me a question when a wrong guess would be expensive to undo.

## Rules for every agent run
1. Work only inside the project folder you were pointed at. Never touch other projects.
2. Never edit `brief.md` or anything in `raw/`.
3. Numbers need units, and a source or a stated assumption. Flag anything you can't verify.
4. Show calculation steps for any engineering math. Verify results a second way (units check, sanity bound).
5. Dispatched runs: just end with a markdown report; the dispatcher saves it to `outputs/` and appends to `log.md`. Interactive runs and skills: write the `outputs/` file and a 2-line `log.md` entry yourself.
6. Commit code on a branch `jarvis/<task-id>`. Push that branch to origin if the repo has a remote. Never commit or push to main, and never force-push.
7. If a task is ambiguous or needs a design decision, stop, write the question to `outputs/`, and mark the task `[!]`.
8. Don't buy, send, or publish anything. Draft only.
