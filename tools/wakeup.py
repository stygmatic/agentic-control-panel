"""Wake-up alerts. Watches the overnight chains and, when something NEEDS YOU, it
  1. pops a loud alarm window on this PC (beeps until you press Stop),
  2. sends a phone push through ntfy.sh (install the free ntfy app, subscribe to your topic from .jarvis/wakeup.json),
  3. optionally places a real phone call through Twilio (fill in the "twilio" block in .jarvis/wakeup.json).
Finished-OK only sends a quiet, low-priority push. Messages contain task ids only, never code or file contents.
Test it:  py -3 tools/wakeup.py --test"""
import base64, datetime as dt, json, re, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

V = Path(__file__).resolve().parent.parent
CFG, ACK = V / ".jarvis" / "wakeup.json", V / ".jarvis" / "wakeup-ack"
LOGS = [V / ".jarvis" / "chain-followup.log"]
NEEDS = re.compile(r"needs you|gave up|chain stopped|NEEDS-ME", re.I)
DONE = re.compile(r"all done", re.I)
NO_WINDOW = 0x08000000


def cfg():
    try:
        return json.loads(CFG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def log(msg):
    try:
        with open(V / ".jarvis" / "wakeup.log", "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass


def push(title, text, urgent):
    topic = cfg().get("ntfy_topic")
    if not topic:
        return False
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=text.encode("utf-8"), method="POST", headers={
        "Title": title, "Priority": "urgent" if urgent else "low", "Tags": "rotating_light" if urgent else "white_check_mark"})
    try:
        urllib.request.urlopen(req, timeout=15).read()
        return True
    except Exception as e:                     # never let an alert failure crash the night
        log(f"push failed: {e}")
        return False


def telegram_call(text):
    """Free voice call through Telegram via CallMeBot (third-party, unofficial). Needs "telegram_call_user" (e.g. @yourname)
    in .jarvis/wakeup.json and a one-time /start sent to @CallMeBot_txtbot in Telegram."""
    user = (cfg().get("telegram_call_user") or "").strip()
    if not user:
        return False
    q = urllib.parse.urlencode({"user": user, "text": text[:240], "lang": "en-US-Standard-B", "rpt": 3, "cc": "yes"})
    try:
        urllib.request.urlopen("http://api.callmebot.com/start.php?" + q, timeout=30).read()
        return True
    except Exception as e:
        log(f"telegram call failed: {e}")
        return False


def call(text):
    t = cfg().get("twilio") or {}
    if not all(t.get(k) for k in ("sid", "token", "from", "to")):
        return False
    say = escape(text)
    body = urllib.parse.urlencode({"To": t["to"], "From": t["from"],
                                   "Twiml": f"<Response><Say voice=\"alice\">{say}</Say><Pause length=\"2\"/><Say voice=\"alice\">{say}</Say></Response>"}).encode()
    req = urllib.request.Request(f"https://api.twilio.com/2010-04-01/Accounts/{t['sid']}/Calls.json", data=body, method="POST")
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{t['sid']}:{t['token']}".encode()).decode())
    try:
        urllib.request.urlopen(req, timeout=20).read()
        return True
    except Exception as e:
        log(f"call failed: {e}")
        return False


def alarm_window(text):
    """Runs in its own process (tkinter wants a main thread). Beeps until Stop is pressed."""
    import threading, tkinter as tk, winsound
    stop = threading.Event()

    def beeper():
        while not stop.is_set():
            for f in (880, 1175, 880, 1175):
                if stop.is_set():
                    return
                winsound.Beep(f, 350)
            time.sleep(1)

    root = tk.Tk()
    root.title("Jarvis needs you")
    root.attributes("-topmost", True)
    root.geometry("460x200+200+150")
    tk.Label(root, text="Jarvis needs you", font=("Segoe UI", 18, "bold"), fg="#b00020").pack(pady=(18, 6))
    tk.Label(root, text=text, wraplength=420, font=("Segoe UI", 11)).pack()

    def done():
        stop.set()
        try:
            ACK.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass
        root.destroy()

    tk.Button(root, text="Stop alarm", font=("Segoe UI", 12), command=done, width=16, height=2).pack(pady=14)
    root.protocol("WM_DELETE_WINDOW", done)
    threading.Thread(target=beeper, daemon=True).start()
    root.mainloop()
    stop.set()


def alert(text):
    log(f"ALERT: {text}")
    try:
        ACK.unlink()
    except OSError:
        pass
    subprocess.Popen([sys.executable, str(Path(__file__)), "--alarm", text], cwd=V, creationflags=NO_WINDOW)
    for n in range(8):                               # phone: push (and call if configured) every 10 min until you stop the alarm
        push("Jarvis needs you", text, True)
        call("Jarvis needs you. " + text)
        telegram_call("Jarvis needs you. " + text)
        for _ in range(10):
            time.sleep(60)
            if ACK.exists():
                log("acknowledged")
                return


def tasks_needing_you():
    out = set()
    for f in (V / "projects").glob("*/tasks.md"):
        for m in re.finditer(r"(?m)^- \[!\] (T-\d+) \|", f.read_text(encoding="utf-8", errors="ignore")):
            out.add(f"{f.parent.name}/{m[1]}")
    return out


def watch():
    pos = {p: (p.stat().st_size if p.exists() else 0) for p in LOGS}
    known = tasks_needing_you()
    log("watching")
    while True:
        time.sleep(30)
        try:
            for p in LOGS:
                if not p.exists():
                    continue
                size = p.stat().st_size
                if size < pos.get(p, 0):
                    pos[p] = 0
                if size > pos.get(p, 0):
                    with open(p, "r", encoding="utf-8", errors="replace") as f:
                        f.seek(pos.get(p, 0))
                        new = f.read()
                    pos[p] = size
                    for line in new.splitlines():
                        if NEEDS.search(line):
                            alert(re.sub(r"^\[[^\]]*\]\s*", "", line)[:160])
                        elif DONE.search(line):
                            push("Jarvis finished", "All queued work is finished.", False)
            now = tasks_needing_you()
            for t in sorted(now - known):
                alert(f"{t} needs you")
            known = now
        except Exception as e:
            log(f"watch error: {e}")


if __name__ == "__main__":
    if "--alarm" in sys.argv:
        alarm_window(sys.argv[sys.argv.index("--alarm") + 1])
    elif "--test" in sys.argv:
        ok = push("Jarvis test", "If you see this, phone alerts work.", True)
        print("Phone push sent." if ok else "No phone push (no topic set up or no internet).")
        print("Phone call placed." if call("This is a test call from Jarvis.") else "No Twilio call (not set up).")
        print("Telegram call placed." if telegram_call("This is a test call from Jarvis.") else "No Telegram call (not set up).")
        alarm_window("This is a test. Press Stop.")
    else:
        watch()
