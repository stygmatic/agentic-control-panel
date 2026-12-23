---
name: plan-today
description: Use automatically at the start of the first session each day, and whenever I ask what to work on, what's next, what my priorities are, or for a plan. Builds today's top 3 and what the AI models can run without me.
---
1. Read every `projects/*/tasks.md`, the last 10 lines of each `log.md`, and yesterday's file in `briefs/`.
2. If a calendar connector is available, check it and note fixed blocks (classes, calls). If not, skip silently.
3. Pick the top 3 priorities. Rank by: unblocks other work > deadline this week > longest-waiting `[!]` item.
4. List what the dispatcher can do without me today (queued non-`me` tasks) and what is running now (`[~]`).
5. List anything stuck: `[!]` tasks, with the question from the matching file in `outputs/`.
6. Write `briefs/YYYY-MM-DD-plan.md` with sections: Top 3, Fixed blocks, Running for me, Waiting on me.
7. Overwrite `briefs/directives.md` with just the Top 3, one line each.
Keep the brief under 25 lines. In chat, give only the Top 3 and the Waiting-on-me list.
