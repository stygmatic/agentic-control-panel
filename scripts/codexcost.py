"""Cost and answer of a `codex exec --json` run.

Codex reports tokens, not dollars. Its session log (~/.codex/sessions/**/rollout-*-<thread id>.jsonl) has the model and the
tokens of every request, also when the run was killed. If that log is missing, the totals in the --json output are used.
Costs are estimates at OpenAI's standard API prices (https://developers.openai.com/api/docs/pricing, checked 2026-12-23),
not what a ChatGPT plan bills. A model that is not listed gets tokens but no cost.
"""
import json, os, re
from pathlib import Path

LONG = 272_000            # requests with more input than this cost more
# model: (input, cached input, output, long input, long cached, long output) in $ per million tokens
PRICES = {
    "gpt-6.3-astra": (8, .40, 40, 16, .80, 60), "gpt-6.2-astra": (8, .40, 40, 16, .80, 60), "gpt-6-astra": (10, 1, 50, 20, 2, 75),
    "gpt-6.2-sol": (2, .10, 10, 4, .20, 15), "gpt-6.1-sol": (2, .10, 10, 4, .20, 15), "gpt-6-sol": (2, .20, 10, 4, .40, 15),
    "gpt-6.1-terra": (1, .05, 5, 2, .10, 7.5), "gpt-6-luna": (.10, .01, .50, .20, .02, .75),
    "gpt-5.6-sol": (5, .50, 30, 10, 1, 45), "gpt-5.6-terra": (2, .20, 12, 4, .40, 18), "gpt-5.6-luna": (.20, .02, 1.2, .40, .04, 1.8),
    "gpt-5.5": (5, .50, 30, 10, 1, 45), "gpt-5.4": (2.5, .25, 15, 5, .50, 22.5), "gpt-5.4-mini": (.75, .075, 4.5) * 2,
    "gpt-5.3-codex": (1.75, .175, 14) * 2, "gpt-5.2": (1.75, .175, 14) * 2, "gpt-5.1": (1.25, .125, 10) * 2,
}


def _home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _rows(text):
    for line in text.splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if isinstance(j, dict):
            yield j


def parse(stdout):
    """What a --json run printed: thread id, final answer, error text, token totals."""
    out = {"thread": "", "text": "", "error": "", "usage": {}}
    for j in _rows(stdout or ""):
        t = j.get("type")
        if t == "thread.started":
            out["thread"] = str(j.get("thread_id") or "")
        elif t == "item.completed" and (j.get("item") or {}).get("type") == "agent_message":
            out["text"] = str(j["item"].get("text") or "")
        elif t == "turn.completed":
            out["usage"] = j.get("usage") or {}
        elif t in ("turn.failed", "error"):
            e = j.get("error") or j.get("message") or ""
            out["error"] = str(e.get("message") if isinstance(e, dict) else e)
    return out


def price(model, u):
    """Estimated dollars for one request. Cached tokens are part of input_tokens; reasoning is part of output_tokens."""
    p = PRICES.get(re.sub(r"-\d{4}-\d\d-\d\d$", "", model or ""))
    if not p:
        return None
    tin, cached, out = (u.get(k) or 0 for k in ("input_tokens", "cached_input_tokens", "output_tokens"))
    a, b, c = p[3:] if tin > LONG else p[:3]
    return (max(0, tin - cached) * a + cached * b + out * c) / 1e6


def _config_model():
    try:
        m = re.search(r'(?m)^model\s*=\s*"([^"]+)"', (_home() / "config.toml").read_text(encoding="utf-8").split("\n[")[0])
        return m[1] if m else ""
    except OSError:
        return ""


def cost(run, model=None):
    """run = parse(stdout). Returns the fields for usage.log, or {} if nothing is known."""
    model, reqs, last = model or "", [], None
    files = list((_home() / "sessions").rglob(f"*{run['thread']}.jsonl")) if re.fullmatch(r"[\w-]{8,}", run["thread"]) else []
    for f in files[:1]:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            break
        for j in _rows(text):
            p = j.get("payload") or {}
            if j.get("type") == "turn_context" and p.get("model"):
                model = str(p["model"])
            info = p.get("info") if p.get("type") == "token_count" else None
            if info and info.get("last_token_usage") and info.get("total_token_usage") != last:   # the same count can be logged twice
                last = info.get("total_token_usage")
                reqs.append((model, info["last_token_usage"]))
    if not reqs and run["usage"]:
        model = model or _config_model()
        reqs = [(model, run["usage"])]
    if not reqs:
        return {}
    costs = [price(m, u) for m, u in reqs]
    return {"cost": None if None in costs else round(sum(costs), 6), "est": True, "model": model or "-",
            "tok_in": sum(u.get("input_tokens") or 0 for _, u in reqs), "tok_out": sum(u.get("output_tokens") or 0 for _, u in reqs)}
