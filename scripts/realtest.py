#!/usr/bin/env python3
"""Real-world Jarvis test using YOUR real Claude Code login. Costs a few cents. Runs in a throwaway copy of the vault.

Test 1: say something in plain English and check the `capture` skill fires on its own (writes decisions.md).
Test 2: dispatch a tiny task through dispatch.py with the real claude CLI (checks argument quoting + stdin + output).

Run:  python scripts/realtest.py
"""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

V = Path(__file__).resolve().parent.parent
PY = sys.executable
ok_all = []


def line(tag, msg): print(f"[{tag}] {msg}", flush=True)


def run(cmd, cwd, inp=None, timeout=240):
    return subprocess.run(cmd, cwd=cwd, input=inp, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    claude = shutil.which("claude")
    print(f"Jarvis REAL test | claude = {claude}\n", flush=True)
    if not claude:
        line("FAIL", "claude not found on PATH"); sys.exit(1)
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-real-"))
    try:
        vault = tmp / "jarvis"
        shutil.copytree(V, vault, ignore=shutil.ignore_patterns(".jarvis", "__pycache__"))
        r = run([PY, "scripts/dispatch.py", "new", "demo"], vault)
        (vault / "projects/demo/brief.md").write_text(
            "# Brief\n\n**Goal:** Small quadcopter for a 2 kg payload.\n**Constraints:** budget $2000.\n**Success criteria:** 15 min hover.\n", encoding="utf-8")

        # Test 1: auto-triggered skill from plain English (this is a real model call)
        prompt = "Quick note for the demo project: we decided to go with a 6S battery pack because the motors need 24 V."
        line("run", "Test 1: plain-English message -> does a skill fire on its own?")
        r = run([claude, "-p", "--output-format", "json"], vault, inp=prompt)
        try:
            j = json.loads(r.stdout); reply = j.get("result", ""); cost = j.get("total_cost_usd")
        except json.JSONDecodeError:
            reply, cost = r.stdout + r.stderr, None
        dec = (vault / "projects/demo/decisions.md").read_text(encoding="utf-8")
        fired = bool(re.search(r"6\s*S", dec)) and "24" in dec
        line("PASS" if fired else "FAIL", "capture skill logged the decision to projects/demo/decisions.md" if fired
             else "decision NOT logged. Claude's reply was: " + reply[:300].replace("\n", " "))
        ok_all.append(fired)
        print("        decisions.md now says:", dec.strip().splitlines()[-1][:160] if fired else "(unchanged)")
        print(f"        reply: {reply[:200]!r}  cost: {cost}", flush=True)
        if not fired and r.returncode != 0:
            print("        stderr:", r.stderr[-400:])

        # Test 2: real dispatch of a tiny task
        (vault / "projects/demo/tasks.md").write_text(
            "# Tasks\n\n- [ ] T-001 | agent:claude | model:haiku | type:docs | dir:. | Summarize brief.md in one sentence\n", encoding="utf-8")
        line("run", "Test 2: dispatcher -> real claude (haiku) with the allowlist and stdin prompt")
        r = run([PY, "scripts/dispatch.py", "--project", "demo"], vault, timeout=300)
        tasks = (vault / "projects/demo/tasks.md").read_text(encoding="utf-8")
        outs = list((vault / "outputs").glob("*T-001*.md"))
        body = outs[0].read_text(encoding="utf-8") if outs else ""
        done = "- [x] T-001" in tasks and bool(outs) and ("quadcopter" in body.lower() or "payload" in body.lower())
        line("PASS" if done else "FAIL", "task completed and the output mentions the brief" if done
             else f"task state/output wrong.\n{r.stdout[-500:]}\n{r.stderr[-500:]}\n{body[:500]}")
        ok_all.append(done)
        if outs: print("        output:", body.strip().splitlines()[-1][:200], flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n=== {sum(ok_all)}/{len(ok_all)} real-world checks passed ===")
    sys.exit(0 if all(ok_all) else 1)


if __name__ == "__main__":
    main()
