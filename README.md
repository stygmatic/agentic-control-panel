# Agentic Control Panel (Jarvis)

A local control panel for running AI coding agents on your own projects. Queue work in plain English, let Claude Code or Codex run it in isolated git worktrees, and watch the tasks, results and cost from one dashboard.

Runs on your PC, with no hosted backend. Built for Windows; the scripts and dashboard are written to work on macOS and Linux too, but that is less tested.

## What it does

- **Task queue and dispatcher.** One line per task in `projects/<slug>/tasks.md`. Each goes to Claude Code, Codex or a plain script.
- **Worktree isolation.** Tasks inside a git repo run on their own `jarvis/T-###` branch. Finished branches are pushed if the repo has an `origin` remote. The dispatcher never merges and never pushes `main`.
- **Dashboard.** Projects, live jobs, worktrees, reports, and an Ask box backed by Claude Code.
- **Cheap-first routing.** Simple questions are answered locally or by a small model before a full agent run is used.
- **Cost board.** Jarvis runs plus every interactive Claude Code terminal on the PC, by project, agent and day. Terminal and Codex costs are estimates at API prices.
- **Notes graph.** Indexes a Markdown/Obsidian vault and gives agents the relevant notes.
- **Autopilot (optional).** Works through the queue unattended, with retries, a daily spend cap and phone alerts.
- **Skills and hooks.** Plain wording triggers skills such as `queue-task`, `plan-today` and `design-review`.
- **Chat sync (optional).** A Chrome extension that files your claude.ai project chats into the vault.

## Quick start (Windows)

Needs Python 3, Git and [Claude Code](https://code.claude.com/docs). Codex CLI is optional. The Python code uses only the standard library.

1. Clone the repo and run `Check Setup.bat`.
2. Run `Start Dashboard.bat` to open the dashboard, or `Start Jarvis.bat` to open Claude Code in the folder.
3. Say what you want: "Start a new rover project", then "Have Claude write a parser for the IMU log".

Desktop window with tray icon and loading screen (needs Node.js): `npx electron app`

## Task format

```
- [ ] T-001 | agent:auto | type:code | dir:repo | Short title | Optional detail
```

`[ ]` queued, `[~]` running, `[x]` done, `[!]` needs you. `agent` is `auto`, `claude`, `codex`, `script` or `me`.

## Layout

| Path | What it is |
|---|---|
| `scripts/bridge.py` | Local server behind the dashboard |
| `scripts/dispatch.py` | Runs tasks |
| `scripts/usage.py`, `scripts/terminals.py` | Cost tracking |
| `scripts/brain.py`, `scripts/chatsync.py` | Notes graph and chat sync |
| `dashboard/index.html` | The dashboard, in one file |
| `app/` | Electron wrapper |
| `tools/` | Autopilot, keep-awake, alerts |
| `.claude/skills/` | Skills |

## Safety: read this first

- **Agents run without permission prompts by default** (`bypassPermissions`), because nobody is there to answer them. To turn that off, put `off` in `.jarvis/autoapprove`. Only point it at repos you trust.
- The server listens on `127.0.0.1` only and needs the token in `.jarvis/token`. Do not expose it to the internet.
- Autopilot spends money unattended. Set `daily_cap_usd` in `.jarvis/autopilot.json`; the default is 40.
- `.gitignore` keeps `.jarvis/`, your projects, notes and outputs out of git. Check `git status` before you push a fork.

## Tests

`python scripts/selftest.py` uses stand-in AI commands, so it is free and needs no login.
