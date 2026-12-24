"""Autopilot. Runs every queued task by itself and fixes or retries the ones that go wrong, within limits.
  - Picks the next queued task (agent auto, claude, codex or script) in file order, across all projects. Tasks for you (agent:me) are skipped.
  - Usage limit  -> waits 30 min and retries.   Crash, kill or timeout -> retries (up to 4 tries).
  - Test or run failure -> ONE automatic repair try per attempt (up to 2): the failure is written into the task so the agent diagnoses it and continues.
  - A design decision (NEEDS-ME), too many failures, or the daily spend cap -> stops and alerts you (PC alarm + phone, see wakeup.py).
    The rest of that project's queue is held until you restart the autopilot; other projects keep running.
  - Keeps the PC awake while it works. Task branches are pushed when a run ends; main is never pushed and nothing is deployed.
Lanes: one agent task, one CPU script and one GPU script (meta lane:gpu) can run at the same time. Tasks in a project keep file order unless they carry parallel:yes.
Settings: .jarvis/autopilot.json  {"daily_cap_usd": 40, "max_tries": 4, "max_fixes": 2}.   Pause: create the file .jarvis/autopilot-pause
Log: .jarvis/chain-followup.log.  Stop it: end pythonw.exe in Task Manager."""
import ctypes, datetime as dt, json, re, subprocess, sys, threading, time
from pathlib import Path

V = Path(__file__).resolve().parent.parent
LOG = V / ".jarvis" / "chain-followup.log"
NO_WINDOW = 0x08000000
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
CRASH = re.compile(r"\(no output from claude\)|exit code (3221225786|-1073741510|-1)\b|Timed out after|Stopped after|CLI not found", re.I)
LIMIT = re.compile(r"hit your .*limit|usage limit", re.I)
TASK = re.compile(r"(?m)^- \[(?P<box>[ ~x!])\] (?P<id>T-\d+) \| (?P<rest>.*)$")


def say(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"[followup {dt.datetime.now():%m-%d %H:%M}] {msg}\n")


def settings():
    d = {"daily_cap_usd": 40, "max_tries": 4, "max_fixes": 2}
    try:
        d.update(json.loads((V / ".jarvis" / "autopilot.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return d


def awake(on):
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED if on else ES_CONTINUOUS)


def projects():
    return sorted(p for p in (V / "projects").iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "tasks.md").exists())


def read_tasks(p):
    return [(m["box"], m["id"], m["rest"]) for m in TASK.finditer((p / "tasks.md").read_text(encoding="utf-8", errors="replace"))]


def next_task(skip, busy_lanes):
    """First queued task whose lane is free. Inside a project tasks keep file order: a task waits for every earlier
    unfinished task, unless it carries parallel:yes (meaning it does not depend on them)."""
    for p in projects():
        earlier_open = False
        for box, tid, rest in read_tasks(p):
            mine = bool(re.search(r"agent:\s*me\b", rest))
            if box == " " and not mine and p.name not in skip and lane_of(rest) not in busy_lanes:
                if not earlier_open or re.search(r"parallel:\s*yes", rest):
                    return p, tid, rest
            if box in " ~!" and not mine:
                earlier_open = True
    return None


def lane_of(rest):
    """agent = Claude or Codex work; cpu = long script; gpu = script tagged lane:gpu. One task per lane at a time."""
    if re.search(r"agent:\s*script", rest):
        return "gpu" if re.search(r"lane:\s*gpu", rest) else "cpu"
    return "agent"


def lanes_busy():
    return {lane_of(rest) for p in projects() for box, _, rest in read_tasks(p) if box == "~"}


def box_of(p, tid):
    return next((b for b, i, _ in read_tasks(p) if i == tid), None)


def set_box(p, tid, new, append=None):
    f = p / "tasks.md"
    s = f.read_text(encoding="utf-8", errors="replace")
    m = re.search(rf"(?m)^- \[(.)\] {tid} \|.*$", s)
    if not m:
        return
    line = m.group(0)
    new_line = f"- [{new}]" + line[5:]
    if append:
        new_line = new_line.rstrip() + " " + append
    f.write_text(s.replace(line, new_line, 1), encoding="utf-8")


def spent_today():
    total, today = 0.0, dt.date.today().isoformat()
    try:
        for line in (V / ".jarvis" / "usage.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if str(x.get("ts", "")).startswith(today):
                total += float(x.get("cost") or 0)
    except OSError:
        pass
    return total


def report(p, tid):
    outs = sorted((V / "outputs").glob(f"*-{p.name}-{tid}-*.md"), key=lambda f: f.stat().st_mtime)
    return outs[-1].read_text(encoding="utf-8", errors="replace") if outs else ""


def run_once(p, tid, rest=""):
    env = dict(__import__("os").environ)
    others = lanes_busy() - {lane_of(rest)}
    if others:
        env["JARVIS_NOTE"] = ("NOTE: another job (" + ", ".join(sorted(others)) + ") is using this PC right now, including most CPU cores and WSL memory. "
                              "Do not start large solves; run any OpenFOAM test on the coarsest mesh with one process, and leave long runs to a queued script task.")
    subprocess.run([sys.executable, "scripts/dispatch.py", "--project", p.name, "--only", tid], cwd=V, creationflags=NO_WINDOW, env=env)


def handle(p, tid, rest, st):
    """Runs one task with retries and repairs. Returns True if it ended done."""
    tries = fixes = 0
    is_script = bool(re.search(r"agent:\s*script", rest))
    while True:
        if spent_today() >= float(st["daily_cap_usd"]):
            say(f"{p.name}/{tid} needs you; daily spend cap of ${st['daily_cap_usd']} reached, stopped")
            return None
        tries += 1
        say(f"{p.name}/{tid} start, try {tries}")
        run_once(p, tid, rest)
        if box_of(p, tid) == "x":
            say(f"{p.name}/{tid} done")
            return True
        rep = report(p, tid)
        head = rep[:1200]
        if LIMIT.search(rep[:1500]) and len(rep) < 2000:
            say("usage limit, waiting 30 min")
            for _ in range(30):
                awake(True)
                time.sleep(60)
            tries -= 1
            set_box(p, tid, " ")
            continue
        if tries >= int(st["max_tries"]):
            say(f"{p.name}/{tid} needs you; gave up after {tries} tries")
            return False
        if CRASH.search(rep) or not rep.strip():
            say(f"{p.name}/{tid} was interrupted or crashed; retrying")
            set_box(p, tid, " ")
            continue
        if "NEEDS-ME:" in head and "test gate failed" not in head:
            say(f"{p.name}/{tid} needs you; a decision is needed")
            return False
        if is_script or fixes >= int(st["max_fixes"]):
            say(f"{p.name}/{tid} needs you; {'a script failed' if is_script else 'repairs did not work'}")
            return False
        fixes += 1
        tail = re.sub(r"\s+", " ", rep[:1500]).replace("|", "/")
        say(f"{p.name}/{tid} failed; automatic repair try {fixes}")
        set_box(p, tid, " ", append=f"AUTO-FIX {fixes}: the previous attempt failed with: {tail}. Diagnose the cause, fix it, continue from the work already in your worktree and do not repeat the same approach.")
        # task text changed: re-read next loop


def main():
    say("autopilot started")
    try:
        import wakeup
        threading.Thread(target=wakeup.watch, daemon=True).start()
    except Exception as e:
        say(f"alerts not started: {e}")
    skip, idle_since = set(), time.time()
    workers = {}                     # lane -> thread
    guard = threading.Lock()

    def work(p, tid, rest, lane):
        try:
            res = handle(p, tid, rest, settings())
            with guard:
                if res is False:
                    skip.add(p.name)         # tasks in a project usually depend on each other: hold the rest of that project until you look
        finally:
            with guard:
                workers.pop(lane, None)

    while True:
        st = settings()
        if (V / ".jarvis" / "autopilot-pause").exists():
            time.sleep(60)
            continue
        with guard:
            mine_busy = set(workers)
        t = next_task(skip, mine_busy | lanes_busy())
        if not t:
            if not workers and time.time() - idle_since > 120:
                awake(False)
            time.sleep(30)
            continue
        idle_since = time.time()
        awake(True)
        p, tid, rest = t
        lane = lane_of(rest)
        if spent_today() >= float(st["daily_cap_usd"]):
            say(f"needs you; daily spend cap of ${st['daily_cap_usd']} reached, waiting")
            time.sleep(1800)
            continue
        th = threading.Thread(target=work, args=(p, tid, rest, lane), daemon=True)
        with guard:
            workers[lane] = th
        th.start()
        time.sleep(5)


try:
    main()
finally:
    awake(False)
