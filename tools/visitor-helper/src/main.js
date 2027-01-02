// 界面只做展示和转达访客的点击；判断、执行都在 Rust 侧。所有外来文字一律用 textContent。
const { invoke } = window.__TAURI__.core;
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const CAPS = { files: "查看文件", write: "写文件", run: "运行命令", open: "打开", control: "操控软件", web: "操控浏览器" };
let folders = [];
let picked = new Map();
let lastPending = "";
let lastLog = "";

function show(phase) {
  for (const p of ["idle", "claiming", "confirm", "connected"]) $(p).hidden = p !== phase;
}

function drawFolders() {
  const box = $("folders");
  box.replaceChildren();
  folders.forEach((f, i) => {
    const row = el("div", null, "folder");
    row.append(el("span", f));
    const x = el("button", "移除");
    x.type = "button";
    x.onclick = () => { folders.splice(i, 1); drawFolders(); };
    row.append(x);
    box.append(row);
  });
}

function drawPending(list) {
  const key = JSON.stringify(list.map((a) => a.id));
  const box = $("pending");
  if (key === lastPending) {
    list.forEach((a) => { const t = box.querySelector(`[data-left="${a.id}"]`); if (t) t.textContent = `${a.left_secs} 秒后自动拒绝`; });
    return;
  }
  lastPending = key;
  box.replaceChildren();
  for (const a of list) {
    const card = el("div", null, a.kind === "敏感操作" ? "ask hot" : "ask");
    card.append(el("div", a.kind, "kind"), el("div", a.title, "title"));
    if (a.detail) card.append(el("pre", a.detail));
    const left = el("div", `${a.left_secs} 秒后自动拒绝`, "muted");
    left.dataset.left = a.id;
    const yes = el("button", "允许", "primary");
    const no = el("button", "拒绝", "danger");
    yes.type = no.type = "button";
    yes.onclick = () => invoke("decide", { id: a.id, yes: true });
    no.onclick = () => invoke("decide", { id: a.id, yes: false });
    const row = el("div", null, "row");
    row.append(yes, no);
    card.append(left, row);
    box.append(card);
  }
}

function drawLog(log) {
  const key = JSON.stringify(log);
  if (key === lastLog) return;
  lastLog = key;
  const box = $("log");
  box.replaceChildren();
  for (const l of log.slice(0, 100)) {
    const t = new Date(l.ts * 1000).toLocaleTimeString();
    box.append(el("li", `${t}  ${l.what}  ${l.target}  —  ${l.result}`, l.result === "完成" ? "" : "bad"));
  }
  if (!log.length) box.append(el("li", "还没有操作", "muted"));
}

async function tick() {
  let s;
  try { s = await invoke("state"); } catch (e) { return; }
  $("error").hidden = !s.error;
  $("error").textContent = s.error;
  if (s.stoppedNote) { $("stopped").hidden = false; setTimeout(() => ($("stopped").hidden = true), 8000); }
  $("who").textContent = s.phase === "connected" ? `已连接到 ${s.host}` : "";
  $("portBadge").hidden = !s.portable;
  show(s.phase);
  connectedNow = s.phase === "connected";
  if (s.phase === "confirm") {
    $("ctitle").textContent = `「${s.title}」`;
    $("chost").textContent = s.host;
    for (const c of document.querySelectorAll('input[value="control"],input[value="web"]')) c.disabled = !s.cuaReady;
  }
  if (s.phase === "connected") {
    $("stitle").textContent = s.title;
    $("sscope").textContent = s.full ? "文件范围：整台电脑" : s.roots.length ? `文件范围：${s.roots.join("、")}` : "没有开放文件";
    $("scaps").textContent = `允许：${s.caps.map((c) => CAPS[c] || c).join("、") || "无"}`;
    $("stopKey").textContent = s.stopKey.replace("CommandOrControl", s.os === "macos" ? "⌘" : "Ctrl").replace("Alt", s.os === "macos" ? "⌥" : "Alt").replace("Shift", s.os === "macos" ? "⇧" : "Shift");
    $("auto").checked = s.auto;
    $("controlBox").hidden = !s.caps.includes("control");
    $("ctrlNow").textContent = s.ctlBusy && !s.control ? "正在操作中，状态稍后刷新" : s.control ? `正在允许操控：${s.apps.join("、")}` : "还没开启";
    drawPending(s.pending);
    drawLog(s.log);
  }
}

async function doManualPair() {
  const raw = $("pairInput").value.trim();
  if (!raw) return;
  $("pairBtn").disabled = true;
  try {
    await invoke("pair_manual", { input: raw });
    $("pairInput").value = "";
    tick();
  } catch (e) {
    tick();
  } finally {
    $("pairBtn").disabled = false;
  }
}
$("pairBtn").onclick = doManualPair;
$("pairInput").onkeydown = (e) => { if (e.key === "Enter") doManualPair(); };

$("addFolder").onclick = async () => {
  const got = await invoke("pick_folders");
  for (const f of got) if (!folders.includes(f)) folders.push(f);
  drawFolders();
};

$("connect").onclick = async () => {
  const full = document.querySelector('input[name="range"]:checked').value === "full";
  const caps = [...document.querySelectorAll('input[name="cap"]:checked')].map((c) => c.value);
  if (full && !confirm("开放整台电脑后，对方的 AI 能读到你账号下的大多数文件。确定吗？")) return;
  $("connect").disabled = true;
  try { await invoke("connect", { folders, full, caps }); }
  catch (e) { alert(String(e)); }
  finally { $("connect").disabled = false; }
};

$("cancel").onclick = () => invoke("disconnect");
$("disconnect").onclick = () => invoke("disconnect");
$("stop").onclick = () => invoke("stop");
$("auto").onchange = (e) => invoke("set_auto", { on: e.target.checked });

$("loadApps").onclick = async () => {
  $("loadApps").disabled = true;
  $("perm").hidden = true;
  try {
    const perm = await invoke("permissions").catch(() => null);
    const p = perm && (perm.structuredContent || perm);
    if (p && (p.accessibility === false || p.screen_recording === false)) {
      $("perm").hidden = false;
      $("perm").replaceChildren(el("span", "需要先在系统设置里允许本软件的「辅助功能」和「屏幕录制」，打开后回来再点一次。"));
      for (const [k, name] of [["accessibility", "打开辅助功能设置"], ["screen", "打开屏幕录制设置"]]) {
        const b = el("button", name); b.type = "button"; b.onclick = () => invoke("open_settings", { which: k }); $("perm").append(b);
      }
      return;
    }
    const apps = await invoke("installed_apps");
    const box = $("apps");
    box.replaceChildren();
    picked = new Map();
    for (const a of apps) {
      const lab = el("label");
      const cb = el("input");
      cb.type = "checkbox";
      cb.onchange = () => (cb.checked ? picked.set(a.id, a) : picked.delete(a.id));
      lab.append(cb, document.createTextNode(` ${a.name}`));
      box.append(lab);
    }
    $("startCtrl").hidden = false;
  } catch (e) { alert(String(e)); }
  finally { $("loadApps").disabled = false; }
};

$("startCtrl").onclick = async () => {
  try { await invoke("start_control", { apps: [...picked.values()] }); }
  catch (e) { alert(String(e)); }
};

// 程序内更新：启动时和每 6 小时问一次 Tower；有新版本只提示，访客点了才更新
let connectedNow = false;
async function checkUpdate() {
  let r; try { r = await invoke("check_update"); } catch (e) { return; }
  if (!r || !r.version) { $("upd").hidden = true; return; }
  $("updText").textContent = `有新版本 ${r.version}（当前 ${r.current}）${r.notes ? "：" + r.notes : ""}`;
  $("upd").hidden = false;
}
$("updBtn").onclick = async () => {
  if (connectedNow && !confirm("更新会先断开当前连接，装好后自动重启。继续吗？")) return;
  $("updBtn").disabled = true; $("updBtn").textContent = "正在下载更新…";
  try { await invoke("install_update"); }
  catch (e) { $("updBtn").disabled = false; $("updBtn").textContent = "更新并重启"; $("updText").textContent = String(e); }
};
checkUpdate();
setInterval(checkUpdate, 6 * 3600 * 1000);

tick();
setInterval(tick, 1000);
