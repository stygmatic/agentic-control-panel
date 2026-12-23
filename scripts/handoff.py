"""Hand a dashboard conversation or project over to a full interactive Claude Code session in a new terminal window.
Ask jobs that ran as a full Claude Code run keep their real session: we resume it. Everything else gets a handoff file
(the question, the answer, the brain briefing, open tasks) that the new session reads first."""
import datetime as dt, os, re, shutil, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
VAULT = Path(__file__).resolve().parent.parent
DIR = VAULT / ".jarvis" / "handoff"


def _brain(slug=None):
    try:
        import brain
        return brain.context(slug) if slug else ""
    except Exception:
        return ""


def _write(name, parts):
    DIR.mkdir(parents=True, exist_ok=True)
    f = DIR / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:30]}.md"
    f.write_text("\n\n".join(p for p in parts if p) + "\n", encoding="utf-8")
    return f


def for_job(job):
    """Returns (handoff file, session id or None)."""
    sess = job.get("session") if job.get("tier") == 3 else None
    ans = (job.get("result") or "").strip() or "(still running or no answer yet)"
    f = _write("ask-" + job["label"], [
        "# Handoff from the Jarvis dashboard",
        f"Started {dt.datetime.now():%Y-%m-%d %H:%M}. I want to keep working on this in a full Claude Code session.",
        "## What I asked\n" + job["label"],
        "## What Jarvis answered\n" + ans,
        "## Context\nRead `80-System/INDEX.md` for the map of my notes and `CLAUDE.md` for the rules. Search the brain before assuming. Continue from the answer above.",
    ])
    return f, sess


def for_project(slug, tasks, outputs):
    note = _brain(slug)
    lines = [f"- [{t['box']}] {t['id']} {t['title']} ({t['agent']})" for t in tasks]
    f = _write("project-" + slug, [
        f"# Handoff: project {slug}",
        f"Started {dt.datetime.now():%Y-%m-%d %H:%M}. I opened this project from the Jarvis dashboard to work on it interactively.",
        "## Brain\n" + (note or "No brain note matched. Check `80-System/INDEX.md`."),
        f"## Project folder\n`projects/{slug}/`. Read brief.md, spec.md, decisions.md and the end of log.md first.",
        "## Tasks\n" + ("\n".join(lines) if lines else "No tasks yet."),
        "## Latest reports\n" + ("\n".join(f"- outputs/{o}" for o in outputs) if outputs else "None yet."),
    ])
    return f


def launch(handoff_file, session=None):
    """Open a terminal in the vault running claude. Returns (launched, command_text)."""
    exe = shutil.which("claude") or "claude"
    rel = handoff_file.relative_to(VAULT).as_posix()
    args = ["--resume", session] if session else [f"Read {rel} first, then continue from there."]
    shown = "claude " + " ".join(f'"{a}"' if " " in a else a for a in args)
    if os.environ.get("JARVIS_NO_LAUNCH") or os.name != "nt":
        return False, shown
    try:
        subprocess.Popen(["cmd.exe", "/k", exe, *args], cwd=VAULT, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return True, shown
    except OSError:
        return False, shown
