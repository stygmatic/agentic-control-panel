const { app, BrowserWindow, Tray, Menu, nativeImage, dialog, shell, Notification, nativeTheme } = require("electron");
nativeTheme.themeSource = "dark";
const { spawn } = require("child_process");
const fs = require("fs"), path = require("path"), http = require("http");

let notifyOn = true, win = null, tray = null, bridge = null, spawned = false, quitting = false;

function vaultCandidates() {
  const exeDir = path.dirname(process.execPath), home = app.getPath("home");
  const list = [path.join(__dirname, "..")];      // running from a clone: the repo itself is the vault
  try { list.push(fs.readFileSync(path.join(exeDir, "jarvis-path.txt"), "utf8").trim()); } catch (e) {}
  try { list.push(fs.readFileSync(path.join(app.getPath("userData"), "vault.txt"), "utf8").trim()); } catch (e) {}
  list.push(path.join(app.getPath("desktop"), "jarvis"), path.join(home, "OneDrive", "Desktop", "jarvis"), path.join(home, "Desktop", "jarvis"));
  return list.filter(Boolean);
}
const isVault = p => { try { return fs.existsSync(path.join(p, "scripts", "bridge.py")); } catch (e) { return false; } };

async function findVault() {
  for (const c of vaultCandidates()) if (isVault(c)) return c;
  const r = await dialog.showOpenDialog({ title: "Select your jarvis folder", properties: ["openDirectory"] });
  if (!r.canceled && isVault(r.filePaths[0])) { fs.writeFileSync(path.join(app.getPath("userData"), "vault.txt"), r.filePaths[0]); return r.filePaths[0]; }
  return null;
}

const probe = (port, token) => new Promise(res => {
  const req = http.get({ host: "127.0.0.1", port, path: "/api/state", headers: { "X-Jarvis-Token": token }, timeout: 1500 }, r => { r.resume(); res(r.statusCode === 200); });
  req.on("error", () => res(false)); req.on("timeout", () => { req.destroy(); res(false); });
});
// all 11 ports at once: Windows takes ~1 s to refuse each closed port, so checking them one by one cost ~10 s per round
async function findPort(token) {
  const ports = Array.from({ length: 11 }, (_, i) => 8765 + i);
  const hits = await Promise.all(ports.map(p => probe(p, token)));
  const i = hits.indexOf(true);
  return i < 0 ? null : ports[i];
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

let bridgeLog = "";
function startBridge(vault) {
  // Don't depend on stdout (Python buffers it when piped on Windows): start it, then poll the port.
  const tries = process.platform === "win32" ? [["py", ["-3", "-u"]], ["python", ["-u"]]] : [["python3", ["-u"]]];
  return new Promise(resolve => {
    let i = 0;
    const attempt = () => {
      if (i >= tries.length) return resolve(false);
      const [exe, pre] = tries[i++];
      const p = spawn(exe, [...pre, path.join("scripts", "bridge.py")], { cwd: vault, windowsHide: true, env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1" } });
      let started = false;
      p.on("error", e => { bridgeLog += `${exe}: ${e.message}\n`; if (!started) attempt(); });
      p.stdout.on("data", d => { bridgeLog += d; if (/Jarvis bridge:/.test(bridgeLog)) spawned = true; });
      p.stderr.on("data", d => { bridgeLog += d; });
      p.on("exit", code => { if (!started) { bridgeLog += `${exe} exited with code ${code}\n`; if (code !== 0) return attempt(); } else if (!quitting && spawned) { dialog.showErrorBox("Jarvis", "The Jarvis server stopped.\n\n" + bridgeLog.slice(-600)); app.quit(); } });
      bridge = p;
      setTimeout(() => { started = true; resolve(true); }, 700);   // survived 0.7 s: treat as started, the port poll decides the rest
    };
    attempt();
  });
}

function getJSON(port, token, p) {
  return new Promise(res => {
    const req = http.get({ host: "127.0.0.1", port, path: p, headers: { "X-Jarvis-Token": token }, timeout: 4000 }, r => {
      let b = ""; r.on("data", d => b += d); r.on("end", () => { try { res(JSON.parse(b)); } catch (e) { res(null); } });
    });
    req.on("error", () => res(null)); req.on("timeout", () => { req.destroy(); res(null); });
  });
}

// Windows toasts: a task finishing or needing you, and Ask answers that arrive while the window is hidden or unfocused
function watchTasks(port, token, show) {
  let boxes = null, jobs = null;
  const toast = (title, body) => {
    if (!notifyOn || !Notification.isSupported()) return;
    const n = new Notification({ title, body: String(body).slice(0, 180), icon: icon() });
    n.on("click", show); n.show();
  };
  setInterval(async () => {
    if (quitting) return;
    const st = await getJSON(port, token, "/api/state");
    if (!st || !st.projects) return;
    const nb = {}, nj = {};
    st.projects.forEach(p => p.tasks.forEach(t => { nb[p.name + "/" + t.id] = { box: t.box, title: t.title }; }));
    (st.jobs || []).forEach(j => { nj[j.id] = j; });
    if (boxes) {
      for (const k in nb) {
        const was = boxes[k] && boxes[k].box, now = nb[k].box;
        if (was === "~" && now === "x") toast("Task done", `${k}: ${nb[k].title}`);
        else if (was && was !== "!" && now === "!") toast("Task needs you", `${k}: ${nb[k].title}`);
      }
      for (const id in nj) {
        const j = nj[id], was = jobs[id];
        if (j.kind === "ask" && j.status !== "running" && was && was.status === "running" && !(win && !win.isDestroyed() && win.isVisible() && win.isFocused()))
          toast(j.status === "done" ? "Jarvis answered" : "Jarvis hit a problem", j.label);
      }
    }
    boxes = nb; jobs = nj;
  }, 5000);
}

function icon() {
  const p = path.join(__dirname, "icon.png");
  return fs.existsSync(p) ? nativeImage.createFromPath(p) : undefined;
}

// ---- splash: shows instantly so the app never looks like it did nothing ----
let splash = null;
function splashHtml() {
  let img = "";
  try { img = "data:image/png;base64," + fs.readFileSync(path.join(__dirname, "icon.png")).toString("base64"); } catch (e) {}
  return "data:text/html;charset=utf-8," + encodeURIComponent(`<!doctype html><meta charset="utf-8"><style>
    html,body{margin:0;height:100%;background:#000;color:#f5f5f7;font:14px -apple-system,"Segoe UI",system-ui,sans-serif;-webkit-user-select:none;user-select:none;overflow:hidden}
    body{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;-webkit-app-region:drag}
    img{width:76px;height:76px;border-radius:50%;animation:b 1.6s ease-in-out infinite}
    @keyframes b{50%{transform:scale(1.06);opacity:.8}}
    h1{margin:0;font-size:20px;font-weight:600;letter-spacing:-.01em}
    #s{color:#8e8e93;font-size:13px;min-height:18px;text-align:center;padding:0 24px}
    .bar{width:160px;height:3px;border-radius:2px;background:#1c1c1e;overflow:hidden}.bar i{display:block;width:40%;height:100%;background:#2997ff;border-radius:2px;animation:m 1.2s ease-in-out infinite}
    @keyframes m{0%{margin-left:-40%}100%{margin-left:100%}}
    body.err .bar,body.err img{display:none}body.err #s{color:#ff453a;white-space:pre-wrap;text-align:left;font:12px ui-monospace,Consolas,monospace;max-height:120px;overflow:auto;width:340px}
    #b{display:none;gap:8px;-webkit-app-region:no-drag}body.err #b{display:flex}
    a{color:#f5f5f7;text-decoration:none;background:#1c1c1e;border-radius:980px;padding:8px 16px;font-weight:600}a.p{background:#2997ff}
  </style><body>${img ? `<img src="${img}">` : ""}<h1>Jarvis</h1><div class="bar"><i></i></div><div id="s">Starting…</div>
  <div id="b"><a class="p" href="jarvis://retry">Try again</a><a id="o" href="jarvis://open" style="display:none">Open anyway</a><a href="jarvis://quit">Quit</a></div>
  <script>window.set=(t,e,o)=>{document.getElementById('o').style.display=o?'':'none';document.getElementById('s').textContent=t;document.body.className=e?'err':''}<\/script></body>`);
}
function showSplash() {
  splash = new BrowserWindow({ width: 440, height: 320, frame: false, resizable: false, center: true, backgroundColor: "#000000", show: true, skipTaskbar: false, title: "Jarvis",
    icon: icon(), webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false } });
  splash.loadURL(splashHtml());
  splash.webContents.on("will-navigate", (e, u) => {
    if (!u.startsWith("jarvis://")) return;
    e.preventDefault();
    if (u.startsWith("jarvis://open")) { if (openAnyway) openAnyway(); return; }
    quitting = true;
    if (u.endsWith("retry")) app.relaunch();
    if (bridge) { try { bridge.kill(); } catch (er) {} }
    app.exit(0);
  });
}
let openAnyway = null;
const say = (t, err, canOpen) => { if (splash && !splash.isDestroyed()) splash.webContents.executeJavaScript(`window.set&&window.set(${JSON.stringify(t)},${!!err},${!!canOpen})`).catch(() => {}); };
const closeSplash = () => { if (splash && !splash.isDestroyed()) splash.destroy(); splash = null; };

// The server answers before its background parts are up. Hold the loading screen until every one of them reports ok.
async function waitForServices(port, token) {
  const ask = msg => new Promise(r => { openAnyway = () => { openAnyway = null; say("Loading your dashboard…"); r(); }; say(msg, true, true); });
  const t0 = Date.now();
  let st = null, last = "";
  while (Date.now() - t0 < 60000) {
    st = await getJSON(port, token, "/api/startup");
    if (st && st.steps) {
      if (st.ready) return;
      if (st.failed) return ask("Part of Jarvis didn't start:\n\n" + st.steps.filter(s => s.state === "failed").map(s => `${s.label}: ${s.error}`).join("\n"));
      const now = st.steps.filter(s => s.state === "starting").map(s => s.label)[0] + "…";
      if (now !== last) say(last = now);
    } else if (st && st.error) return ask("An older Jarvis server is already running, so newer parts are missing.\nClose the \"Start Dashboard\" window, then try again.");
    await sleep(200);
  }
  return ask("Jarvis is taking too long to start.\n\n" + ((st && st.steps) || []).filter(s => s.state !== "ok").map(s => `Still waiting: ${s.label}`).join("\n"));
}

async function boot() {
  showSplash();
  say("Finding your vault…");
  const vault = await findVault();
  if (!vault) return say("Couldn't find your jarvis folder.", true);
  say("Starting the Jarvis server…");
  await startBridge(vault);
  let token = "", port = null;
  const t0 = Date.now();
  for (let i = 0; i < 100 && !port; i++) {                     // up to ~30 s
    try { token = fs.readFileSync(path.join(vault, ".jarvis", "token"), "utf8").trim(); } catch (e) {}
    if (token) port = await findPort(token);
    if (!port) { const sec = Math.round((Date.now() - t0) / 1000); if (sec >= 3) say(`Waiting for the server… ${sec}s`); await sleep(300); }
  }
  if (!port) return say("Couldn't start the Jarvis server.\nMake sure Python 3 is installed.\n\n" + (bridgeLog.slice(-700) || "(no output from the server)"), true);
  await waitForServices(port, token);
  say("Loading your dashboard…");
  const url = `http://127.0.0.1:${port}/?token=${token}`;
  win = new BrowserWindow({ width: 1440, height: 920, minWidth: 900, minHeight: 600, backgroundColor: "#000000", title: "Jarvis", icon: icon(), autoHideMenuBar: true, show: false,
    webPreferences: { backgroundThrottling: false, contextIsolation: true, sandbox: true, nodeIntegration: false } });
  win.setMenuBarVisibility(false);
  const reveal = () => { closeSplash(); if (win && !win.isDestroyed()) { win.show(); win.focus(); } };
  win.webContents.once("did-finish-load", reveal);
  setTimeout(reveal, 10000);                                   // never leave the splash up if the page is slow
  win.loadURL(url);
  // dashboard stays local; anything external opens in the normal browser
  win.webContents.setWindowOpenHandler(({ url: u }) => { if (/^https?:/.test(u) && !u.startsWith(`http://127.0.0.1:${port}`)) shell.openExternal(u); return { action: "deny" }; });
  win.webContents.on("will-navigate", (e, u) => { if (!u.startsWith(`http://127.0.0.1:${port}`)) { e.preventDefault(); if (/^(https?|obsidian):/.test(u)) shell.openExternal(u); } });
  win.on("close", e => { if (!quitting) { e.preventDefault(); win.hide(); } });   // X hides to tray; tasks keep running
  const ic = icon();
  tray = new Tray(ic ? ic.resize({ width: 16, height: 16 }) : nativeImage.createEmpty());
  tray.setToolTip("Jarvis");
  const show = () => { if (win && !win.isDestroyed()) { win.show(); win.focus(); } };
  tray.on("click", show);
  const flag = path.join(app.getPath("userData"), "notify-off");
  notifyOn = !fs.existsSync(flag);
  watchTasks(port, token, show);
  tray.setContextMenu(Menu.buildFromTemplate([{ label: "Open Jarvis", click: show },
    { label: "Notifications", type: "checkbox", checked: notifyOn, click: m => { notifyOn = m.checked; try { notifyOn ? fs.unlinkSync(flag) : fs.writeFileSync(flag, "1"); } catch (e) {} } }, { label: "Open vault folder", click: () => shell.openPath(vault) }, { type: "separator" }, { label: "Quit Jarvis", click: () => app.quit() }]));
}

app.setAppUserModelId("com.jarvis.app");
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => { if (win && !win.isDestroyed()) { win.show(); win.focus(); } else if (splash && !splash.isDestroyed()) splash.focus(); });
  app.whenReady().then(boot);
  app.on("before-quit", () => { quitting = true; if (bridge) { try { bridge.kill(); } catch (e) {} } });
  app.on("window-all-closed", e => { if (!quitting) e.preventDefault(); });
}
