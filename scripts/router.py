"""Cheap-first routing for dashboard Ask.
Tier 1: answered straight from local state, no AI, no cost.
Tier 2: short generic questions go to Haiku with no tools and a tiny context; it replies ESCALATE if it can't.
Tier 3: the full Claude Code run in the vault (skills, hooks, files)."""
import re, shutil, subprocess, tempfile, json
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent

WORK = re.compile(r"\b(build|write|implement|create|make|fix|add|research|design|refactor|queue|dispatch|run|start|plan|triage|review|draft|update|delete|remove|change|edit|test|deploy|commit|push|merge|capture|save|wrap|close|find me|look up|search)\b", re.I)
PERSONAL = re.compile(r"\b(my|our|we|jarvis|project|projects|task|tasks|vault|brain|note|notes|repo|work on|going)\b", re.I)


def _lines(st):
    out = []
    for p in st["projects"]:
        for t in p["tasks"]:
            out.append((p["name"], t))
    return out


def tier1(text, st, usage):
    t = text.strip().lower().rstrip("?.! ").replace("build mode", "mode")
    if len(t) > 90 or WORK.search(t) and not re.search(r"\b(running|queued|done)\b", t):
        return None
    if re.search(r"\b(what'?s|what is|whats|which|show|list|any)\b.*\b(running|queued|in the queue|finished|done|needs? me|waiting|failed)\b", t) \
            or re.fullmatch(r"(queue|queue status|status|task status|board)", t):
        names = {" ": "queued", "~": "running", "x": "done", "!": "needs you"}
        rows = _lines(st)
        if not rows:
            return "No tasks anywhere yet."
        res = []
        for box in ("~", "!", " ", "x"):
            items = [f"- {p}/{x['id']}: {x['title']}" for p, x in rows if x["box"] == box]
            if items and (box != "x" or re.search(r"done|finished", t)):
                res.append(f"**{names[box].capitalize()} ({len(items)})**\n" + "\n".join(items[:15]))
        return "\n\n".join(res) or "Nothing running, queued, or waiting on you."
    if re.search(r"\b(build )?mode\b", t) and re.search(r"\b(what|which|current)\b", t):
        m = st.get("mode", "prototype")
        return f"Build mode: **{m}** (" + ("fast, Claude" if m == "prototype" else "slower, fewer issues, Codex") + ")."
    if re.search(r"\b(spent|spend|cost|usage|tokens)\b", t) and re.search(r"\b(how much|what|show|today|week|total)\b", t):
        a, w, al = usage["today"], usage["week"], usage["all"]
        return (f"**Today:** ${a['cost']:.2f} over {a['runs']} runs ({a['secs'] / 60:.1f} min)\n**7 days:** ${w['cost']:.2f} over {w['runs']} runs\n"
                f"**All time:** ${al['cost']:.2f} over {al['runs']} runs\n{usage['cheap_answers']} questions answered without a full run.")
    if re.search(r"\b(directives?|today'?s plan)\b", t) and re.search(r"\b(what|show|read)\b", t):
        return st.get("directives") or "No directives yet today."
    if re.search(r"\b(review|held|waiting)\b.*\bchats?\b|\bchats?\b.*\b(review|held|waiting)\b", t):
        n = st.get("review", 0)
        return f"{n} chat(s) waiting for your review in the Brain tab." if n else "No chats waiting for review."
    return None


def wants_haiku(text):
    t = text.strip()
    if len(t) > 240 or WORK.search(t) or PERSONAL.search(t):
        return False
    return t.endswith("?") or bool(re.match(r"(what|how|why|when|where|which|who|is|are|does|do|can|should|explain|define|difference)\b", t, re.I))


SYS = ("You answer short general questions for an engineer. Be accurate and concise (a few sentences). "
       "If the question needs the user's files, notes, projects, current events, tools, or you are not confident, reply with exactly: ESCALATE")


def haiku(text, claude_exe=None):
    """Returns (answer or None, info dict). None means escalate."""
    exe = claude_exe or shutil.which("claude")
    if not exe:
        return None, {}
    cwd = tempfile.mkdtemp(prefix="jarvis-t2-")
    try:
        for extra in (["--tools", ""], []):
            r = subprocess.run([exe, "-p", "--model", "haiku", "--output-format", "json", "--no-session-persistence", *extra],
                               input=SYS + "\n\nQuestion: " + text, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd, timeout=120)
            if r.returncode == 0 or "unknown option" not in (r.stderr or "").lower():
                break
        if r.returncode != 0:
            return None, {}
        try:
            ans = str(json.loads(r.stdout).get("result", "")).strip()
        except ValueError:
            return None, {}
        if not ans or ans.upper().startswith("ESCALATE"):
            return None, {"raw": r.stdout}
        return ans, {"raw": r.stdout}
    except (subprocess.TimeoutExpired, OSError):
        return None, {}
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
