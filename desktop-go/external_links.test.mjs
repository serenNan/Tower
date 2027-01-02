// 运行：node --test external_links.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const code = fs.readFileSync(new URL("./external_links.js", import.meta.url), "utf8");

function page(url = "http://127.0.0.1:8792/s") {
  const location = new URL(url), sent = [], opened = [];
  let onClick = null;
  const window = { open: (...a) => { opened.push(a); return "小窗"; }, chrome: { webview: { postMessage: (m) => sent.push(m) } } };
  const ctx = vm.createContext({ window, chrome: window.chrome, location, URL, document: { addEventListener: (_, f) => { assert.equal(onClick, null, "重复注入不该挂两次"); onClick = f; } } });
  const run = () => vm.runInContext(code, ctx);
  run();
  const click = (href, { target = "", download = false, handled = false } = {}) => {
    const u = new URL(href, location), a = { href: u.href, origin: u.origin, protocol: u.protocol, target, hasAttribute: () => download };
    let stopped = false;
    onClick({ target: { closest: () => a }, defaultPrevented: handled, preventDefault: () => { stopped = true; } });
    return stopped;
  };
  return { window, sent, opened, run, click, hooked: () => onClick !== null };
}

test("外链和新窗口交给系统浏览器", () => {
  const p = page();
  p.run();
  assert.equal(p.click("https://example.com/a_(b)~c?x=1&y=2"), true);
  assert.equal(p.click("/doc", { target: "_blank" }), true);
  assert.equal(p.window.open("https://example.com/open", "_blank"), null);
  assert.deepEqual(p.sent, ["BO:https://example.com/a_%28b%29%7Ec?x=1&y=2", "BO:http://127.0.0.1:8792/doc", "BO:https://example.com/open"]);
});

test("站内链接、下载、页面自己处理过的点击都不动", () => {
  const p = page();
  assert.equal(p.click("/s?id=1"), false);
  assert.equal(p.click("https://example.com/f.zip", { download: true }), false);
  assert.equal(p.click("https://example.com/", { handled: true }), false);
  assert.equal(p.click("javascript:void 0"), false);
  assert.deepEqual(p.sent, []);
});

test("空白窗口照旧打开；启动页不接管", () => {
  const p = page();
  assert.equal(p.window.open("about:blank"), "小窗");
  assert.equal(page("http://wails.localhost/").hooked(), false);
});
