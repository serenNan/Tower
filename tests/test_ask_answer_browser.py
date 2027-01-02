"""总管处答题、斜杠里的常用词、顿号当斜杠：真浏览器里按键点按走一遍，接口用假数据。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: E402,F401 先把核心加载起来
from tower_app.features.web.chat import mirror_ui_awbtn, mirror_ui_input  # noqa: E402
from tower_plugins.hub_answer import ui as answer  # noqa: E402
from tower_plugins.phrases import ui as phrases  # noqa: E402

STUB = r"""
var P="w1:p1",c=document.getElementById("chat"),f=document.getElementById("say"),t=document.getElementById("txt"),hooks=[],mounts=[],SENT=[],OPENED=[],PEND=[{id:"hub-told",text:"旧的"},{id:"q",text:"用户自己引用的"}];
var $=function(i){return document.getElementById(i)};function gap(){return 0}function down(){}function pdItems(){return PEND}function pdSet(x){PEND=x}function pdFind(){return null}function artOpen(x){OPENED.push(x.id)}window.tnViewer={open:function(a,n){OPENED.push([a,n])}};window.OPENED=OPENED;
f.addEventListener("submit",function(e){e.preventDefault();SENT.push(t.value)});t.addEventListener("keydown",function(e){if(e.key==="Enter"&&!e.isComposing){e.preventDefault();f.requestSubmit()}});
"""
DRIVER = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const html = fs.readFileSync(process.argv[2], 'utf8'), browser = await loadPlaywright().chromium.launch({ executablePath: resolveShell().shell }), out = {};
const aw = (pane, key, n, text) => ({ pane, name: '#' + pane, identity: 'i', turn: 't', blocked: false, asks: [{ key, n, text, notes: [] }] });
async function open() {
  const page = await browser.newPage(), s = { page, posts: [], errors: [], rows: [aw('p2', 'k1', 2, '你拍 甲：做（建议）/不做')], status: 200 };
  page.setDefaultTimeout(4000); page.on('pageerror', e => s.errors.push(e.message));
  await page.route('**/*', r => {
    const q = r.request(), path = new URL(q.url()).pathname, json = (o, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(o) });
    if (path === '/hub-answer/list') return json({ rows: s.rows });
    if (path === '/hub-answer/send') { s.posts.push([q.postDataJSON(), q.headers()['x-board-token']]); if (s.hang) return; return s.status === 200 ? json({ ok: true }) : json({ error: '变了', changed: true }, s.status); }
    if (path === '/phrases/list') return s.down ? json({ error: '清单文件坏了' }, 500) : json({ rows: [{ id: 'a', name: '收尾', text: '关之前看一下 12 号' }, { id: 'b', name: '看日志', text: '先看日志再动手' }] });
    if (path.endsWith('/slash')) return json({ items: [{ name: 'compact', desc: '压缩', kind: 'builtin' }] });
    return r.fulfill({ contentType: 'text/html', body: html });
  });
  await page.goto('http://tower.test/s/w1:p1'); return s;
}
async function answering() {
  const s = await open(), p = s.page, o = {}; await p.clock.install(); await p.reload();
  await p.click('.ha-hd'); const pick = () => p.click('.ha-b.pri');
  await pick(); await p.getByText('撤回').click(); await p.clock.runFor(4000); o.undone = s.posts.length;
  await pick(); await p.clock.runFor(2900); o.early = s.posts.length; await p.clock.runFor(200); await p.locator('.ha-st.ok').waitFor();
  o.sent = s.posts.map(x => [x[0].pane, x[0].answers, x[1]]); o.told = await p.evaluate(() => PEND.map(x => x.text));
  s.rows = [aw('p3', 'k2', 1, '你拍 乙：合/不合')]; await p.clock.runFor(5200); await p.getByText('#p3', { exact: true }).first().waitFor(); s.status = 409;
  await p.locator('.ha-b', { hasText: /^合$/ }).click(); await p.clock.runFor(3100); await p.getByText('看新问题').waitFor(); o.changed = s.posts.length;
  await p.getByText('看新问题').click(); s.status = 200; await p.locator('.ha-b', { hasText: /^合$/ }).click();
  await p.evaluate(() => window.dispatchEvent(new Event('pagehide'))); await p.locator('.ha-st.ok').waitFor(); o.left = s.posts.length; await p.clock.runFor(4000); o.once = s.posts.length;
  s.rows = [aw('p4', 'k3', 1, '你拍 丙：去/不去')]; await p.clock.runFor(5200); s.hang = true; await p.locator('.ha-b', { hasText: /^去$/ }).click();
  await p.evaluate(() => window.dispatchEvent(new Event('pagehide'))); await p.getByText('正在送出').waitFor();
  await p.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))); await p.locator('.ha-b', { hasText: /^去$/ }).waitFor(); o.back = await p.getByText('正在送出').count();
  return { ...o, errors: s.errors };
}
async function files() {
  const o = {};
  for (const width of [390, 1280]) {
    const s = await open(), p = s.page, doc = { id: 'd:t/a.md', kind: 'doc', title: '方案<img src=x onerror=alert(1)>', url: '/f/t/a.md', reader_url: '/docs/r?doc=t/a.md', ext: 'md' }, pic = n => ({ id: 'i' + n, kind: 'image', title: '图' + n, url: '/i/' + n, reader_url: '', ext: 'png' });
    await p.setViewportSize({ width, height: 844 });
    const row = aw('p2', 'k1', 1, '你拍 甲：做/不做'); Object.assign(row.asks[0], { refs: [doc], also: [pic(1), pic(2)], more: 3 }); row.asks.push({ key: 'k2', n: 2, text: '你拍 乙：合/不合', notes: [] }); s.rows = [row]; await p.reload();
    await p.click('.ha-hd'); await p.locator('.ha-rc').first().waitFor();
    const r = o[width] = { tall: await p.evaluate(() => Math.min(...[...document.querySelectorAll('.ha-rc')].map(x => x.offsetHeight))), wide: await p.evaluate(() => document.documentElement.scrollWidth > innerWidth) };
    r.title = await p.locator('.ha-rc span').first().innerText(); r.raw = await p.locator('.ha-rc span img').count(); r.small = await p.locator('.ha-rf small').allInnerTexts();
    await p.locator('.ha-rc').first().click(); await p.locator('.ha-rc.im').nth(1).click(); r.opened = await p.evaluate(() => OPENED);
    await p.locator('.ha-b', { hasText: /^不做$/ }).click(); await p.locator('.ha-own input').nth(1).fill('再想想'); await p.evaluate(() => window.dispatchEvent(new Event('pagehide'))); await p.reload(); await p.locator('.ha-b[aria-pressed=true]').waitFor();
    r.kept = [await p.locator('.ha-b[aria-pressed=true]').innerText(), await p.locator('.ha-own input').nth(1).inputValue(), s.posts.length]; r.errors = s.errors; await p.close();
  }
  return o;
}
async function typing() {
  const s = await open(), p = s.page, o = {}, val = () => p.locator('#txt').inputValue(), sent = () => p.evaluate(() => SENT.splice(0)), up = q => p.locator(q).isVisible();
  const type = async x => { await p.locator('#txt').fill(''); await p.locator('#txt').focus(); await p.keyboard.type(x); await p.waitForTimeout(80); };
  const names = () => p.locator('.slp li b').allInnerTexts(), enter = () => p.keyboard.press('Enter');
  await type('/'); await p.getByText('先看日志再动手').waitFor(); o.all = await names(); await p.keyboard.press('ArrowDown'); await enter(); o.filled = [await val(), await sent()];
  await type('/收'); o.filter = await names(); await enter(); o.picked = [await val(), await sent()];
  await type('/compact'); o.exact = (await names())[0]; await enter(); o.command = await sent();
  await type('/comp'); await enter(); o.half = [await val(), await sent()];
  await type('/12 号'); await type('/号'); o.short = await up('.slp .no'); await type('/12'); o.byText = await names();
  for (const x of ['#', '#12', '改 #收']) { await type(x); o['hash' + x] = await up('.slp'); } await enter(); o.hashSent = await sent();
  await type(''); await p.keyboard.insertText('、'); await p.locator('.slp li').first().waitFor(); o.slash = await val(); await p.keyboard.insertText('收尾'); await p.waitForTimeout(80); await enter(); o.viaMark = await val();
  await type(''); await p.keyboard.insertText('、看'); await p.waitForTimeout(80); o.together = [await val(), await names()];
  await type('甲、'); o.plain = await val();
  await p.locator('#txt').fill(''); o.composing = await p.evaluate(() => { t.dispatchEvent(new CompositionEvent('compositionstart')); t.value = '、'; t.dispatchEvent(new InputEvent('input', { bubbles: true, isComposing: true })); return t.value; });
  await p.evaluate(() => t.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true }))); await p.waitForTimeout(50); o.composed = await val();
  await type('报关、仓储'); await p.keyboard.press('Home'); await p.keyboard.press('Shift+ArrowRight'); await p.keyboard.press('Shift+ArrowRight'); await p.keyboard.press('Backspace'); await p.waitForTimeout(50); o.cut = await val();
  await p.keyboard.insertText('清关'); o.retyped = await val();
  await type(''); await p.evaluate(() => { t.value = '、第二点'; t.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertFromPaste' })); }); o.pasted = await val();
  await type('/12'); await enter(); o.weak = [await val(), await sent()]; await type('/12'); await p.keyboard.press('ArrowDown'); await enter(); o.weakPicked = await val();
  await type('/日'); const on = () => p.locator('.slp li[aria-selected=true]').count(); o.strong = await on(); await p.keyboard.type('志再'); await p.waitForTimeout(80); o.turned = [await on(), await names()]; await enter(); o.turnedSent = [await val(), await sent()];
  await type('/收'); await p.evaluate(() => { t.blur(); t.focus(); }); await p.waitForTimeout(250); o.refocused = await up('.slp');
  s.down = true; await type('/管理'); await enter(); await p.locator('.ph-win').waitFor(); o.down = await p.locator('.ph-win [role=alert]').innerText(); await p.keyboard.press('Escape'); s.down = false;
  await type('/管理'); await enter(); await p.locator('.ph-r').first().waitFor(); o.manage = [await p.locator('.ph-r').count(), await val()]; await p.keyboard.press('Escape'); o.closed = await p.locator('.ph-win').count();
  return { ...o, errors: s.errors };
}
try { [out.answering, out.typing, out.files] = await Promise.all([answering(), typing(), files()]); } finally { await browser.close(); }
console.log(JSON.stringify(out));
"""


def page_html():
    js = "\n".join((STUB, mirror_ui_awbtn.AWBTN_JS, answer.JS, phrases.JS, mirror_ui_input.INP_JS))  # 和真页面一样：插件在输入框脚本前面
    return (f'<!doctype html><meta charset="utf-8"><style>{answer.CSS}{phrases.CSS}{mirror_ui_input.INP_CSS}</style><body data-csrf="tok"><div id="chat"></div>'
            f'{answer.bar("w1:p1")}<form id="say"><textarea id="txt"></textarea></form><script>(function(){{{js}\nwindow.t=t;window.SENT=SENT;'
            'Object.defineProperty(window,"PEND",{get:function(){return PEND}});mounts.forEach(function(m){m()})})()</script></body>')


class AskAnswerBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            shell = (ROOT / "tests/tools/playwright_shell.mjs").as_uri()
            (Path(tmp) / "d.mjs").write_text(DRIVER.replace("__SHELL__", shell), encoding="utf-8")
            (Path(tmp) / "p.html").write_text(page_html(), encoding="utf-8")
            done = subprocess.run(["node", str(Path(tmp) / "d.mjs"), str(Path(tmp) / "p.html")], capture_output=True, text=True, timeout=60, check=False)
        if done.returncode:
            raise AssertionError(done.stderr[-1500:])
        cls.got = json.loads(done.stdout)

    def test_answering(self):
        got = self.got["answering"]
        self.assertEqual((got["errors"], got["undone"], got["early"]), ([], 0, 0))  # 撤回了就不送；三秒没到也不送
        self.assertEqual(got["sent"], [["p2", [{"key": "k1", "head": "第2条「你拍 甲」：", "say": "做（建议）"}], "tok"]])
        self.assertEqual(got["told"], ["用户自己引用的"])  # 答完不往总管的待发条放东西，旧版留下的清掉
        self.assertEqual((got["changed"], got["left"], got["once"], got["back"]), (2, 3, 3, 0))  # 变了能重答；离开页面补送一次，不重复；退回来不卡在「正在送出」

    def test_files_open_from_the_card(self):
        for width, got in self.got["files"].items():
            with self.subTest(width=width):
                self.assertEqual((got["errors"], got["wide"], got["raw"], got["title"]), ([], False, 0, "方案<img src=x onerror=alert(1)>"))
                self.assertGreaterEqual(got["tall"], 40 if width == "390" else 32)
                self.assertEqual(got["small"], ["这次回复里还有（不只是这一条的）", "还有 3 个，去原会话看"])
                self.assertEqual(got["opened"], ["d:t/a.md", [["/i/1", "/i/2"], 1]])  # 图片能左右翻
                self.assertEqual(got["kept"], ["不做", "再想想", 0])  # 离开去看讲解页，退回来选的写的都还在，也没误发

    def test_page_order_matches_the_real_one(self):
        from tower_app.features.web.chat import mirror_sessions_ui as ui
        self.assertIn("inMore;", ui._JS_TAIL)  # 输入框脚本在插件槽位之后

    def test_typing(self):
        got = self.got["typing"]
        self.assertEqual(got["errors"], [])
        self.assertEqual(got["all"], ["收尾", "看日志", "管理常用词", "/compact"])
        self.assertEqual((got["filled"], got["filter"], got["picked"]), (["先看日志再动手", []], ["收尾"], ["关之前看一下 12 号", []]))  # 只填不发
        self.assertEqual((got["exact"], got["command"], got["half"]), ("/compact", ["/compact"], ["/compact ", []]))  # 指令照旧
        self.assertEqual((got["short"], got["byText"]), (True, ["收尾"]))  # 一个字只认短名，两个字起才搜正文
        self.assertEqual([got["hash#"], got["hash#12"], got["hash改 #收"], got["hashSent"]], [False, False, False, ["改 #收"]])  # 井号就是普通字
        self.assertEqual((got["slash"], got["viaMark"], got["together"]), ("/", "关之前看一下 12 号", ["/看", ["看日志"]]))
        self.assertEqual((got["plain"], got["composing"], got["composed"]), ("甲、", "、", "/"))
        self.assertEqual((got["cut"], got["retyped"], got["pasted"]), ("、仓储", "清关、仓储", "、第二点"))  # 删剩的、粘贴的顿号是正文
        self.assertEqual((got["weak"], got["weakPicked"], got["down"]), (["/12", ["/12"]], "关之前看一下 12 号", "清单文件坏了"))
        self.assertEqual((got["strong"], got["turned"], got["turnedSent"]), (1, [0, ["看日志"]], ["/日志再", ["/日志再"]]))  # 接着打成只有正文对得上，就不再选中
        self.assertTrue(got["refocused"])  # 弹窗关掉、焦点回来马上打字，面板不能被上一次失焦收走
        self.assertEqual((got["manage"], got["closed"]), ([2, ""], 0))


if __name__ == "__main__":
    unittest.main()
