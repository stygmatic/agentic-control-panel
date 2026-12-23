const $ = id => document.getElementById(id);
const DEF = { token: "", port: 8765, days: 30, status: null, busy: 0 };
const ago = t => { const m = Math.round((Date.now() - t) / 60000); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };

function pill(kind, text) { $("pill").className = "pill " + kind; $("pt").textContent = text; }

function render(s) {
  const st = s.status, busy = s.busy && Date.now() - s.busy < 120000;
  $("now").disabled = !!busy; $("now").textContent = busy ? "Syncing…" : "Sync now";
  $("set").open = $("set").open || !s.token;
  $("stats").hidden = !(st && st.ok);
  const msg = $("msg"); msg.className = "";
  if (!s.token) { pill("bad", "Token needed"); msg.textContent = "Paste your Jarvis token in Settings (it's in .jarvis\\token), then press Save."; return; }
  if (busy) { pill("busy", "Syncing"); msg.textContent = "Reading your claude.ai chats and sending new ones to Jarvis."; return; }
  if (!st) { pill("", "Not synced yet"); msg.textContent = "Open claude.ai in a tab and press Sync now."; return; }
  if (st.ok) {
    pill("ok", "Synced " + ago(st.at));
    $("n").textContent = st.new || 0; $("u").textContent = st.updated || 0; $("s").textContent = st.skipped || 0;
    msg.textContent = st.note || `Looked at ${st.checked} of ${st.listed} chats. The rest are already known or older than the look-back window.`;
  } else {
    pill("bad", "Problem " + ago(st.at)); msg.className = "bad"; msg.textContent = st.error;
  }
}

const load = async () => render(await chrome.storage.local.get(DEF));
chrome.storage.onChanged.addListener(load);          // updates live while the popup is open
setInterval(load, 20000);

$("save").onclick = async () => {
  await chrome.storage.local.set({ token: $("token").value.trim(), port: +$("port").value || 8765, days: +$("days").value || 30 });
  $("save").textContent = "Saved"; setTimeout(() => $("save").textContent = "Save", 1200);
};

$("now").onclick = async () => {
  const msg = $("msg");
  const tabs = await chrome.tabs.query({ url: "https://claude.ai/*" });
  if (!tabs.length) { msg.className = "bad"; msg.textContent = "Open claude.ai in a tab first."; return; }
  await chrome.storage.local.set({ busy: Date.now() });
  let reached = false;
  for (const t of tabs) {
    try { await chrome.tabs.sendMessage(t.id, { type: "sync-now" }); reached = true; }
    catch (e) {   // tab was opened before the extension loaded: add the script and try again
      try {
        await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] });
        await new Promise(r => setTimeout(r, 400));
        await chrome.tabs.sendMessage(t.id, { type: "sync-now" }); reached = true;
      } catch (e2) { /* try the next tab */ }
    }
  }
  if (!reached) { await chrome.storage.local.set({ busy: 0 }); msg.className = "bad"; msg.textContent = "Couldn't reach a claude.ai tab. Reload it (F5) and try again."; }
};

$("pgo").onclick = async () => {
  const msg = $("msg"), tabs = await chrome.tabs.query({ url: "https://claude.ai/*" });
  if (!tabs.length) { msg.className = "bad"; msg.textContent = "Open claude.ai in a tab first."; return; }
  await chrome.storage.local.set({ busy: Date.now() });
  const m = { type: "import-project", name: $("pname").value, target: $("ptarget").value.trim() };
  let ok = false;
  for (const t of tabs) {
    try { await chrome.tabs.sendMessage(t.id, m); ok = true; break; }
    catch (e) { try { await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] }); await new Promise(r => setTimeout(r, 400)); await chrome.tabs.sendMessage(t.id, m); ok = true; break; } catch (e2) {} }
  }
  if (!ok) { await chrome.storage.local.set({ busy: 0 }); msg.className = "bad"; msg.textContent = "Couldn't reach a claude.ai tab. Reload it (F5) and try again."; }
};

chrome.storage.local.get(DEF).then(s => { $("token").value = s.token; $("port").value = s.port; $("days").value = s.days; render(s); });
