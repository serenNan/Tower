// 关闭会话前端的假 DOM：只实现 CLOSE_JS 用到的那些（body/main/确认层/fetch/location/setTimeout）。
// 目的：真跑一遍真实脚本，验证「确认前严格比对当前会话」和「两种结果各自的动作」。
const calls = [];
let pending = [];            // 未完成的 fetch 回调
let timers = [];
let nav = "";

function el(extra) {
  const e = Object.assign({
    textContent: "", disabled: false, hidden: false, dataset: {},
    _at: {},
    setAttribute(k, v) { this._at[k] = String(v); },
    getAttribute(k) { return k in this._at ? this._at[k] : null; },
    focus() {},
    closest() { return null; },
  }, extra || {});
  return e;
}

const parts = {
  ".cl-ok": el(), ".cl-cancel": el(), ".cl-what": el(), ".cl-note": el(),
  "[data-cl-error]": el(),
};
const box = el({ querySelector(sel) { return parts[sel] || null; } });
const main = el({ dataset: { pid: "" } });
const body = el({ dataset: { csrf: "tok" } });
const handlers = {};

globalThis.document = {
  body,
  getElementById(id) { return id === "cl-confirm" ? box : id === "main" ? main : null; },
  addEventListener(n, fn) { (handlers[n] = handlers[n] || []).push(fn); },
};
globalThis.location = { set href(v) { nav = v; }, get href() { return nav; } };
globalThis.setTimeout = (fn) => { timers.push(fn); return timers.length; };
globalThis.fetch = (u, o) => {
  const call = { url: u, method: o.method, body: o.body, headers: o.headers };
  calls.push(call);
  return new Promise((res) => { pending.push(res); });
};
// closest 只认自己那条选择器，且就地挂在同一个对象上：脚本里 clBusy 改的是 parts[".cl-ok"]，
// 点出来的必须是同一个按钮，否则 disabled 状态对不上。
function tag(sels, e) {
  const list = [].concat(sels);
  e.closest = (s) => (list.some((x) => s === x || s === x.split(" ").pop()) ? e : null);
  return e;
}
const okBtn = tag(["#cl-confirm .cl-ok", ".cl-ok"], parts[".cl-ok"]);
const cancelBtn = tag(["#cl-confirm .cl-cancel", ".cl-cancel"], parts[".cl-cancel"]);

globalThis.clH = {
  calls, parts, box, main, okBtn, nav: () => nav,
  clickCloseMore(pane) {
    const btn = tag(["[data-close-more]"], el());
    btn.getAttribute = (k) => (k === "data-close-more" ? pane : null);
    (handlers.click || []).forEach((fn) => fn({ preventDefault() {}, target: btn }));
  },
  clickConfirm() {
    (handlers.click || []).forEach((fn) => fn({ preventDefault() {}, target: okBtn }));
  },
  clickCancel() {
    (handlers.click || []).forEach((fn) => fn({ preventDefault() {}, target: cancelBtn }));
  },
  async reply(status, data) {
    const fn = pending.shift();
    if (!fn) throw new Error("没有在等回包的请求");
    fn({ status, ok: status === 200, json: () => Promise.resolve(data) });
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
  },
  flushTimers() { timers.splice(0).forEach((fn) => fn()); },
  resetTimers() { timers = []; },
  reset() { calls.length = 0; pending.length = 0; timers = []; nav = ""; },
};
