"""快速跳转面板：只读路由、遮码、最近活动排序与全页接入；不绑定端口。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests.test_mirror_server import srv  # noqa: E402
import tower_app.features.web.home.mirror_docs_index as dix  # noqa: E402
import tower_app.features.web.chat.mirror_keys as keys  # noqa: E402
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402


class PaletteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(self.tmp)
        env = {"TOWER_TASKS_FILE": str(root / "tasks.json"), "TOWER_COMPANIES_FILE": str(root / "companies.md"),
               "TOWER_COMPANIES_DIR": str(root / "companies"), "TOWER_MIRROR_ROOTS": "{}",
               "TOWER_USAGE_CACHE": str(root / "usage.json"), "TOWER_MIRROR_PINS": str(root / "pins.json"),
               "TOWER_BOARD_STATUS_DIR": str(root / "status"), "TOWER_DOCS_SEEN": str(root / "seen.json")}
        self.enterContext(mock.patch.dict(os.environ, env))
        self.enterContext(mock.patch.object(srv.sess.pb, "_herdr", return_value=None))
        self.enterContext(mock.patch.object(srv, "read_key", return_value="test-key"))
        self.handler = object.__new__(srv.Handler)
        self.handler.command = "GET"
        self.handler.server = SimpleNamespace(hosts={"mirror.test"})
        self.handler.headers = {"Host": "mirror.test"}
        self.handler.reply = mock.Mock()
        self.old, self.new = root / "old.jsonl", root / "new.jsonl"
        for path, mt in ((self.old, 10), (self.new, 30)):
            path.write_text("")
            os.utime(path, (mt, mt))
        self.groups = [("工作区", [dict(id="w1:p1", name="#7 旧标题", status="在跑", color="#1f9d55"),
                                  dict(id="w1:p2", name="总管", status="等确认", color="#e5484d"),
                                  dict(id="w1:p3", name="#18 无台账", status="空闲", color="#8b8d98")])]
        self.tasks = {"w1:p1": dict(id=7, title="新标题 password=HIDDEN", company="客户 token=PRIVATE")}
        self.enterContext(mock.patch.object(dix, "by_pane", return_value=self.tasks))
        self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=self.groups))
        self.enterContext(mock.patch.object(srv.sess, "transcript_path",
                                           side_effect=lambda p: {"w1:p1": self.old, "w1:p2": self.new}.get(p["id"])))

    def get(self, path="/palette/m"):
        self.handler.path = path
        self.handler.do_GET()
        return self.handler.reply.call_args.args

    def test_readonly_feed_raw_text_and_sorts_all_sessions_by_activity(self):
        code, body, ctype = self.get()
        self.assertEqual((code, ctype), (200, "application/json"))
        rows = json.loads(body)
        self.assertEqual([r["pane"] for r in rows], ["w1:p2", "w1:p1", "w1:p3"])
        self.assertEqual(rows[1], dict(id=7, pane="w1:p1", title="新标题 password=HIDDEN",
                                       company="客户 token=PRIVATE", status="在跑", color="#1f9d55"))
        self.assertEqual((rows[0]["id"], rows[0]["title"], rows[0]["company"]), (None, "总管", ""))
        self.assertEqual((rows[2]["id"], rows[2]["title"]), (18, "无台账"))
        self.assertIn("HIDDEN", body)  # 本地展示原文
        self.assertIn("PRIVATE", body)

    def test_host_and_missing_key_are_rejected_before_listing(self):
        with mock.patch.object(srv.sess, "sessions") as sessions:
            self.handler.headers["Host"] = "evil.test"
            self.assertEqual(self.get()[0], 404)
            self.handler.headers["Host"] = "mirror.test"
            with mock.patch.object(srv, "read_key", return_value=""):
                self.assertEqual(self.get()[0], 503)
            sessions.assert_not_called()

    def test_herdr_down_returns_unavailable_instead_of_empty_results(self):
        with mock.patch.object(srv.sess, "sessions", return_value=None):
            self.assertEqual(self.get()[0], 503)

    def test_empty_sessions_and_missing_transcript(self):
        with mock.patch.object(srv.sess, "sessions", return_value=[]):
            self.assertEqual(self.get()[:2], (200, "[]"))
        self.new.unlink()
        self.assertEqual([r["pane"] for r in json.loads(self.get()[1])], ["w1:p1", "w1:p2", "w1:p3"])

    def test_shortcuts_modal_and_theme_contract(self):
        import tower_app.features.web.home.mirror_ui_palette as ui
        for part in ('e.metaKey', 'e.ctrlKey', '"p"', 'e.preventDefault()', 'e.stopImmediatePropagation()',
                     '"Escape"', '"ArrowUp"', '"ArrowDown"', '"Enter"', 'e.isComposing', 'q.focus()',
                     'encodeURIComponent(s.pane)', '"/palette/m"', 'textContent', 'e.origin!==location.origin'):
            self.assertIn(part, ui.PALETTE_JS)
        self.assertIn(ui.PALETTE_CSS, nav.CSS)
        for token in ("--bg", "--fg", "--line", "--sel", "--mute"):
            self.assertIn(f"var({token})", ui.PALETTE_CSS)
        self.assertIn("⌘ P / Ctrl P", [k[1] for k in keys.KEYS])
        self.assertIn('all=[];items=[];ix=0;if(list)list.innerHTML=""', ui.PALETTE_JS)
        self.assertIn("window.tnArts", ui.PALETTE_JS)
        self.assertIn("window.tnDocPane", ui.PALETTE_JS)

    def test_palette_includes_recent_docs_capped_without_extra_cache(self):
        import tower_app.features.web.home.mirror_palette as mp
        cat = SimpleNamespace(metadata={
            f"/tmp/d{i}.md": dict(key=f"tower/d{i}.md", title=f"方案 {i}", col="tower",
                                  url=f"/f/tower/d{i}.md", mt=100 + i)
            for i in range(70)
        })
        with mock.patch.object(mp.materials, "flat_files", return_value=cat):
            code, body, _ = self.get()
        self.assertEqual(code, 200)
        rows = json.loads(body)
        docs = [r for r in rows if r.get("kind") == "doc"]
        self.assertEqual(len(docs), mp.DOC_LIMIT)
        self.assertEqual(docs[0]["title"], "方案 69")
        self.assertEqual(docs[0]["reader_url"], "/docs/r?doc=tower%2Fd69.md")

    def test_upgraded_palette_css_and_js_syntax(self):
        import subprocess
        import tower_app.features.web.home.mirror_ui_palette as ui
        js = ui.PALETTE_JS.removeprefix("<script>").removesuffix("</script>")
        res = subprocess.run(["node", "--check", "-"], input=js, text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        for css_part in ("backdrop-filter", ".tnp-tabs", ".tnp-tab", ".tnp-grp", ".tnp-hi", "min-height:40px", "tower-voice{visibility:hidden}", "var(--ask)", "var(--done)", "var(--you)"):
            self.assertIn(css_part, ui.PALETTE_CSS)
        self.assertNotIn("#8b5cf6", ui.PALETTE_CSS)
        self.assertNotIn("#0ea5e9", ui.PALETTE_CSS)

    def test_upgraded_palette_spa_switch_actions_nav_recent_and_xss_safe(self):
        import subprocess
        import tower_app.features.web.home.mirror_ui_palette as ui
        js = ui.PALETTE_JS.removeprefix("<script>").removesuffix("</script>")
        driver = r"""
const assert = require('assert');
function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', id: '', hidden: false, value: '', tabIndex: 0, href: '', title: '',
    dataset: {}, style: {}, attrs: {}, children: [], listeners: {}, parentNode: null,
    isConnected: true, _text: '', _html: '',
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'href') this.href = String(v);
      if (k === 'class') this.className = String(v);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = String(v);
      }
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : (k === 'href' ? this.href : null); },
    removeAttribute(k) { delete this.attrs[k]; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    dispatch(ev, e) { (this.listeners[ev] || []).forEach(fn => fn(e || {})); },
    click() { this.clicked = (this.clicked || 0) + 1; this.dispatch('click', { target: this, preventDefault() {} }); },
    focus() { document.activeElement = this; },
    scrollIntoView() {},
    classList: {
      contains(c) { return el.className.split(/\s+/).includes(c); },
      toggle(c, on) {
        const set = new Set(el.className.split(/\s+/).filter(Boolean));
        if (on) set.add(c); else set.delete(c);
        el.className = [...set].join(' ');
      }
    },
    closest(sel) {
      let cur = this;
      while (cur) {
        if (sel === '.tnp-tab' && cur.className.split(/\s+/).includes('tnp-tab')) return cur;
        if (sel === '.tnp-clr' && cur.className.split(/\s+/).includes('tnp-clr')) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    get textContent() {
      if (this.children.length) return this.children.map(c => c.textContent).join('');
      return this._text;
    },
    set textContent(v) { this._text = String(v == null ? '' : v); this.children = []; },
    get innerHTML() { return this._html; },
    set innerHTML(v) {
      this._html = String(v);
      this.children = [];
      if (this._html.includes('class="tnp-q"')) {
        const q = makeEl('input'); q.className = 'tnp-q';
        const clr = makeEl('button'); clr.className = 'tnp-clr'; clr.hidden = true;
        const tabs = makeEl('div'); tabs.className = 'tnp-tabs';
        const list = makeEl('ul'); list.className = 'tnp-list'; list.id = 'tnpList';
        this._map = { '.tnp-q': q, '.tnp-clr': clr, '.tnp-tabs': tabs, '.tnp-list': list };
      }
    },
    querySelector(sel) {
      if (this._map && this._map[sel]) return this._map[sel];
      for (const c of this.children) {
        if (sel === 'span' && c.tagName === 'SPAN') return c;
        if (sel === 'svg' && c.tagName === 'SVG') return c;
        if (sel === '.tnp-hi' && (c.className || '').includes('tnp-hi')) return c;
        const found = c.querySelector ? c.querySelector(sel) : null;
        if (found) return found;
      }
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      (function walk(node) {
        for (const c of node.children || []) {
          const cn = c.className || '';
          if (sel === '.tnp-row' && cn.includes('tnp-row')) out.push(c);
          if (sel === '.tnp-grp' && cn.includes('tnp-grp')) out.push(c);
          if (sel === '.tnp-hi' && cn.includes('tnp-hi')) out.push(c);
          if (sel === '.tnp-tab' && cn.includes('tnp-tab')) out.push(c);
          walk(c);
        }
      })(this);
      return out;
    },
  };
  return el;
}
function makeNavLink(href, label, off) {
  const a = makeEl('a');
  a.setAttribute('href', href);
  a.setAttribute('aria-label', label);
  if (off) a.className = 'off';
  const sp = makeEl('span'); sp.textContent = label;
  a.appendChild(sp);
  return a;
}
const navLinks = [
  makeNavLink('/s', '会话', false),
  makeNavLink('/todo', '待办', false),
  makeNavLink('/quota', '额度', false),
  makeNavLink('/disabled', '已关', true),
];
const setBtn = makeEl('button'); setBtn.id = 'tnSet';
const newBtn = makeEl('button'); newBtn.id = 'ns-open';
const sleepBtn = makeEl('button'); sleepBtn.id = 'sleepbtn'; sleepBtn.disabled = false; sleepBtn.hidden = false;
const storage = {};
global.localStorage = {
  getItem(k) { return k in storage ? storage[k] : null; },
  setItem(k, v) { storage[k] = String(v); },
  removeItem(k) { delete storage[k]; },
};
const winListeners = {};
global.window = global;
global.self = global;
global.top = global;
global.location = { origin: 'http://127.0.0.1:8792', href: 'http://127.0.0.1:8792/s/w1%3Ap1', pathname: '/s/w1%3Ap1' };
global.addEventListener = (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); };
global.document = {
  documentElement: { dataset: { theme: 'light' } },
  activeElement: null,
  body: makeEl('body'),
  createElement: makeEl,
  createTextNode(t) { return { nodeType: 3, textContent: String(t), children: [] }; },
  getElementById(id) {
    if (id === 'tnSet') return setBtn;
    if (id === 'ns-open') return newBtn;
    let found = null;
    (function walk(n) {
      if (n.id === id) found = n;
      for (const c of n.children || []) walk(c);
    })(document.body);
    return found;
  },
  querySelector(sel) {
    if (sel === '.head #sleepbtn') return sleepBtn;
    const m = /^\.tn a\[href="([^"]+)"\]$/.exec(sel);
    if (m) return navLinks.find(a => a.href === m[1]) || null;
    return null;
  },
  querySelectorAll(sel) {
    if (sel === '.tn a[href]') return navLinks;
    return [];
  },
};
const navCalls = [], themeCalls = [], styleCalls = [];
global.window.towerReminderNavigate = u => navCalls.push(u);
global.window.tnAppearance = { set(v) { themeCalls.push(v); document.documentElement.dataset.theme = v === 'dark' ? 'dark' : 'light'; } };
global.window.tnChatStyle = { set(v) { styleCalls.push(v); if (v === 'bubble') document.documentElement.dataset.chatStyle = 'bubble'; else delete document.documentElement.dataset.chatStyle; } };
const sampleRows = [
  { id: 'P', pane: 'w1:p9', title: 'Alma 调研 <img onerror=1>', company: '个人', status: '在跑', color: '#1f9d55' },
  { id: 7, pane: 'w1:p7', title: '订单修复', company: '测试客户', status: '等确认', color: '#e5484d' },
  { kind: 'doc', key: 'tower/plan.md', title: '命令面板方案', col: 'tower', url: '/f/tower/plan.md', reader_url: '/docs/r?doc=tower%2Fplan.md' },
];
global.fetch = () => Promise.resolve({ ok: true, json: () => Promise.resolve(sampleRows) });
""" + "\n" + js + r"""
async function main() {
  window.tnPalette();
  await new Promise(r => setTimeout(r, 10));
  const box = document.body.children.find(c => c.className === 'tnp');
  assert.ok(box && !box.hidden, 'palette should open');
  const q = box.querySelector('.tnp-q');
  const list = box.querySelector('.tnp-list');
  const tabs = box.querySelector('.tnp-tabs').querySelectorAll('.tnp-tab');
  assert.ok(tabs.length >= 5, 'should render category tabs');
  const groups = list.querySelectorAll('.tnp-grp').map(g => g.textContent);
  assert.ok(groups.includes('会话') && groups.includes('快捷操作') && groups.includes('功能页面'), 'groups: ' + groups.join(','));
  // Disabled nav link must not appear
  assert.ok(!list.querySelectorAll('.tnp-row').some(r => r.textContent.includes('已关')), 'disabled nav link must be skipped');
  // Search with multi-token & highlight + XSS safety
  q.value = 'alma 调研';
  q.dispatch('input');
  const rows1 = list.querySelectorAll('.tnp-row');
  assert.strictEqual(rows1.length, 1, 'should match single session');
  assert.ok(rows1[0].textContent.includes('<img onerror=1>'), 'raw text preserved via textContent');
  assert.ok(rows1[0].querySelectorAll('.tnp-hi').length >= 1, 'matched text highlighted');
  // Pick session -> SPA navigate without reload & records recent
  rows1[0].click();
  assert.deepStrictEqual(navCalls, ['/s/w1%3Ap9'], 'should use towerReminderNavigate');
  assert.strictEqual(location.href, 'http://127.0.0.1:8792/s/w1%3Ap1', 'should not reload page');
  // Re-open -> Recent group appears at top without duplicate
  window.tnPalette();
  await new Promise(r => setTimeout(r, 10));
  const groups2 = list.querySelectorAll('.tnp-grp').map(g => g.textContent);
  assert.strictEqual(groups2[0], '最近使用', 'recent section should appear first');
  const p9Rows = list.querySelectorAll('.tnp-row').filter(r => r.textContent.includes('Alma 调研'));
  assert.strictEqual(p9Rows.length, 1, 'recent item must not duplicate in sessions group');
  // Filter to actions via Tab key and trigger dark theme
  (winListeners.keydown || []).forEach(fn => fn({ key: 'Tab', preventDefault(){}, stopImmediatePropagation(){} }));
  (winListeners.keydown || []).forEach(fn => fn({ key: 'Tab', preventDefault(){}, stopImmediatePropagation(){} }));
  // Tab 1: sess, Tab 2: act
  const actRows = list.querySelectorAll('.tnp-row');
  assert.ok(actRows.some(r => r.textContent.includes('深色')), 'actions tab should include dark mode toggle');
  q.value = '深色';
  q.dispatch('input');
  list.querySelectorAll('.tnp-row')[0].click();
  assert.deepStrictEqual(themeCalls, ['dark'], 'should toggle to dark theme');
  // Open again and click nav page '/todo'
  window.tnPalette();
  await new Promise(r => setTimeout(r, 10));
  q.value = '待办';
  q.dispatch('input');
  list.querySelectorAll('.tnp-row')[0].click();
  assert.strictEqual(navLinks[1].clicked, 1, 'picking nav page should click real .tn link');
  // Multi-category search must render flat without interleaved/duplicate group headers
  window.tnPalette();
  await new Promise(r => setTimeout(r, 10));
  q.value = '会话';
  q.dispatch('input');
  assert.ok(list.querySelectorAll('.tnp-row').length >= 3, 'multi-category search should hit sessions, actions, nav');
  assert.strictEqual(list.querySelectorAll('.tnp-grp').length, 0, 'search mode must not render interleaved group headers');
  // Fallback to location.href when towerReminderNavigate is absent
  delete window.towerReminderNavigate;
  window.tnPalette();
  await new Promise(r => setTimeout(r, 10));
  q.value = '订单修复';
  q.dispatch('input');
  list.querySelectorAll('.tnp-row')[0].click();
  assert.strictEqual(location.href, '/s/w1%3Ap7', 'fallback should set location.href');
  console.log('ALL_OK');
}
main().catch(e => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(["node", "-e", driver], text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("ALL_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
