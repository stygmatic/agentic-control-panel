#!/usr/bin/env python3
"""Run this yourself to create (or change) the single shared teammate login. Run with --off to disable it.
The password is never shown or stored: only a salted scrypt hash goes into .jarvis/team.json."""
import base64, getpass, hashlib, json, os, sys
from pathlib import Path

F = Path(__file__).resolve().parent.parent / ".jarvis" / "team.json"
if "--off" in sys.argv:
    F.unlink(missing_ok=True); print("Team login turned off."); sys.exit()
user = input("Teammate username: ").strip()
pw = getpass.getpass("Password (min 10 characters): ")
if not user or len(pw) < 10 or pw != getpass.getpass("Repeat password: "):
    sys.exit("Not saved: username needed, password 10+ characters, and both entries must match.")
salt = os.urandom(16)
h = hashlib.scrypt(pw.encode("utf-8")[:200], salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
F.parent.mkdir(exist_ok=True)
F.write_text(json.dumps({"user": user, "salt": base64.b64encode(salt).decode(), "hash": base64.b64encode(h).decode()}), encoding="utf-8")
print("Saved. Restart is not needed. Share the Tailscale address, username and password with your teammate.")
