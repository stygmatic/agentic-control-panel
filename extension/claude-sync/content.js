// Runs on claude.ai. Uses your logged-in session to list chats, then hands new or changed ones to the background worker.
(() => {
  if (window.__jarvisSync) return; window.__jarvisSync = true;
  const MIN_GAP_MS = 10 * 60 * 1000, MAX_PER_RUN = 40, BATCH = 5;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const send = m => chrome.runtime.sendMessage(m);

  async function getJSON(path) {
    const r = await fetch(path, { credentials: "include", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(`claude.ai ${r.status} for ${path.split("?")[0]}`);
    return r.json();
  }
  function textOf(m) {
    if (typeof m.text === "string" && m.text.trim()) return m.text;
    return (m.content || []).filter(b => b && b.type === "text" && b.text).map(b => b.text).join("\n");
  }
  const alive = () => { try { return !!(chrome.runtime && chrome.runtime.id); } catch (e) { return false; } };
  async function sync(manual) {
    if (!alive()) return;                              // extension was reloaded: this old copy goes quiet
    try { await run(manual); } catch (e) { if (alive()) throw e; }
  }
  async function run(manual) {
    const { lastRun = 0 } = await chrome.storage.local.get("lastRun");
    if (!manual && Date.now() - lastRun < MIN_GAP_MS) return;
    await chrome.storage.local.set({ lastRun: Date.now() });
    const cfg = await send({ type: "cfg" });
    if (!cfg || !cfg.ok) return;                       // background already stored the error for the popup
    try {
      const orgs = await getJSON("/api/organizations");
      const org = (orgs.find(o => (o.capabilities || []).includes("chat")) || orgs[0]).uuid;
      const list = await getJSON(`/api/organizations/${org}/chat_conversations`);
      const cutoff = Date.now() - cfg.days * 864e5;
      const todo = list.filter(c => {
        const k = cfg.known[c.uuid];
        if (!k) return Date.parse(c.updated_at) >= cutoff;            // brand-new chat inside the look-back window
        return k.d === "added" && (c.updated_at || "") > (k.u || "");   // a chat already in the brain got new messages
      }).sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || "")).slice(0, MAX_PER_RUN);
      let sent = { new: 0, updated: 0, skipped: 0 }, batch = [];
      const flush = async () => {
        if (!batch.length) return;
        const r = await send({ type: "ingest", chats: batch }); batch = [];
        if (!r.ok) throw new Error(r.error);
        for (const k in sent) sent[k] += r.result[k] || 0;
      };
      for (const c of todo) {
        const full = await getJSON(`/api/organizations/${org}/chat_conversations/${c.uuid}?tree=True&rendering_mode=messages&render_all_tools=true`);
        const messages = (full.chat_messages || []).map(m => ({ role: m.sender === "human" ? "user" : "assistant", text: textOf(m).slice(0, 20000), ts: m.created_at }))
          .filter(m => m.text.trim());
        if (messages.length) batch.push({ uuid: c.uuid, title: c.name || full.name || "Untitled", created_at: c.created_at, updated_at: c.updated_at, model: c.model || "", messages });
        if (batch.length >= BATCH) await flush();
        await sleep(300);
      }
      await flush();
      await send({ type: "status", status: { ok: true, listed: list.length, checked: todo.length, ...sent } });
    } catch (e) {
      await send({ type: "status", status: { ok: false, error: String(e.message || e) } });
    }
  }

  // One-off: copy every chat of a claude.ai Project into a Jarvis project (no classifier, you chose the destination).
  async function importProject(name, target) {
    await chrome.storage.local.set({ busy: Date.now() });
    const cfg = await send({ type: "cfg" });
    if (!cfg || !cfg.ok) return;
    try {
      const orgs = await getJSON("/api/organizations");
      const org = (orgs.find(o => (o.capabilities || []).includes("chat")) || orgs[0]).uuid;
      let projs = [];
      try { projs = await getJSON(`/api/organizations/${org}/projects`); } catch (e) { throw new Error("Couldn't list your Claude projects: " + e.message); }
      const want = name.trim().toLowerCase(), nm = p => String(p.name || "").toLowerCase();
      const proj = projs.find(p => nm(p) === want) || projs.find(p => nm(p).includes(want));
      if (!proj) throw new Error(`No Claude project called "${name}". Found: ` + (projs.map(p => p.name).slice(0, 15).join(", ") || "none"));
      const list = await getJSON(`/api/organizations/${org}/chat_conversations`);
      const mine = list.filter(c => c.project_uuid === proj.uuid || (c.project && c.project.uuid === proj.uuid));
      if (!mine.length) throw new Error(`Found the project "${proj.name}" but none of the ${list.length} chats in your list are marked as belonging to it.`);
      let done = 0, batch = [];
      const flush = async () => {
        if (!batch.length) return;
        const r = await send({ type: "ingest", chats: batch, project: target }); batch = [];
        if (!r.ok) throw new Error(r.error);
        done += (r.result && r.result.imported) || 0;
      };
      for (const c of mine) {
        const full = await getJSON(`/api/organizations/${org}/chat_conversations/${c.uuid}?tree=True&rendering_mode=messages&render_all_tools=true`);
        const messages = (full.chat_messages || []).map(m => ({ role: m.sender === "human" ? "user" : "assistant", text: textOf(m).slice(0, 20000), ts: m.created_at })).filter(m => m.text.trim());
        if (messages.length) batch.push({ uuid: c.uuid, title: c.name || full.name || "Untitled", created_at: c.created_at, updated_at: c.updated_at, model: c.model || "", messages });
        if (batch.length >= BATCH) await flush();
        await sleep(300);
      }
      await flush();
      await send({ type: "status", status: { ok: true, listed: list.length, checked: mine.length, new: done, updated: 0, skipped: 0,
        note: `Copied ${done} chat${done === 1 ? "" : "s"} from the Claude project "${proj.name}" into ${target}.` } });
    } catch (e) {
      await send({ type: "status", status: { ok: false, error: String(e.message || e) } });
    }
  }
  if (alive()) chrome.runtime.onMessage.addListener(m => { if (m && m.type === "sync-now") sync(true);
    if (m && m.type === "import-project") importProject(m.name, m.target); });
  sync(false);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && alive()) sync(false); });
})();
