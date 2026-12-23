// Talks to the local Jarvis bridge (127.0.0.1 only). The content script on claude.ai reads your chats using your own
// logged-in session; this worker is the only thing that sends them anywhere, and only to your own machine.
const DEFAULTS = { port: 8765, days: 30, token: "" };

async function cfg() {
  const s = await chrome.storage.local.get(DEFAULTS);
  return { ...DEFAULTS, ...s };
}
async function bridge(path, opts = {}) {
  const c = await cfg();
  if (!c.token) throw new Error("Paste your Jarvis token in the extension popup first.");
  // The dashboard falls back to the next free port if 8765 is busy, so try a few.
  const ports = [c.port, ...Array.from({ length: 10 }, (_, i) => 8765 + i)].filter((p, i, a) => a.indexOf(p) === i);
  let lastErr = null; const tried = [];
  for (const port of ports) {
    let r;
    try {
      r = await fetch(`http://127.0.0.1:${port}${path}`, {
        ...opts, headers: { "X-Jarvis-Token": c.token, "Content-Type": "application/json", ...(opts.headers || {}) },
      });
    } catch (e) { lastErr = e; tried.push(`${port}: ${e && e.message || e}`); continue; }
    if (r.status === 401) { lastErr = new Error("Jarvis rejected the token. Re-copy it from .jarvis\\token."); if (port === ports[ports.length - 1]) throw lastErr; continue; }
    if (!r.ok) throw new Error("Jarvis bridge error " + r.status);
    if (port !== c.port) await chrome.storage.local.set({ port });
    return r.json();
  }
  await chrome.storage.local.set({ lastTried: tried.slice(0, 4).join(" | ") });
  throw lastErr || new Error("Failed to fetch");
}
async function setStatus(status) { await chrome.storage.local.set({ busy: 0, status: { ...status, at: Date.now() } }); }

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    try {
      if (msg.type === "cfg") {
        const c = await cfg(); const k = await bridge("/api/chats/known");
        reply({ ok: true, known: k.known, days: c.days });
      } else if (msg.type === "ingest") {
        const r = await bridge("/api/chats/ingest", { method: "POST", body: JSON.stringify({ chats: msg.chats, project: msg.project || undefined }) });
        reply({ ok: true, result: r });
      } else if (msg.type === "status") {
        await setStatus(msg.status); reply({ ok: true });
      }
    } catch (e) {
      const text = /Failed to fetch/.test(String(e)) ? "Jarvis isn't running. Open the Jarvis app and leave it open (closing the window with X keeps it running in the tray)." : String(e.message || e);
      await setStatus({ ok: false, error: text });
      reply({ ok: false, error: text });
    }
  })();
  return true;
});
