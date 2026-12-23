#!/usr/bin/env python3
"""Start the dispatcher detached so Claude Code does not wait on it. Works on Windows, macOS and Linux.
Usage: dispatch_bg.py --all | <project> | <project> <T-###>
"""
import subprocess, sys
from pathlib import Path

V = Path(__file__).resolve().parent.parent
a = sys.argv[1:]
if not a:
    sys.exit("usage: dispatch_bg.py --all | <project> [T-###]")
args = ["--all"] if a[0] == "--all" else ["--project", a[0]] + (["--only", a[1]] if len(a) > 1 else [])
(V / ".jarvis").mkdir(exist_ok=True)
log = open(V / ".jarvis" / "dispatch.log", "a", encoding="utf-8")
kw = {}
if sys.platform == "win32":
    kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
else:
    kw["start_new_session"] = True
p = subprocess.Popen([sys.executable, str(V / "scripts" / "dispatch.py"), *args], cwd=V,
                     stdout=log, stderr=log, stdin=subprocess.DEVNULL, **kw)
print(f"started pid {p.pid} ({' '.join(args)}); log: .jarvis/dispatch.log")
