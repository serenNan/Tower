"""对话表格导 CSV/复制（mirror_ui_table）与上下文圆环一键压缩（mirror_ui_ring）单元测试。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))


class TableExportTest(unittest.TestCase):
    def test_table_module_css_js_syntax_and_wiring(self):
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        import tower_app.features.web.chat.mirror_ui_table as tbl
        res = subprocess.run(["node", "--check", "-"], input=tbl.TABLE_JS, text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        for token in ("var(--line)", "var(--card)", "var(--sunk)", "var(--fg)", "var(--mute)", "var(--sel)", "var(--run)", "min-height:40px"):
            self.assertIn(token, tbl.TABLE_CSS)
        self.assertIn(tbl.TABLE_CSS, ui.CSS)
        self.assertIn("tblDecorate(root)", ui.JS)

    def test_table_decorate_tsv_and_rfc4180_csv_with_bom(self):
        import tower_app.features.web.chat.mirror_ui_table as tbl
        driver = r"""
const assert = require('assert');
function makeCell(tag, txt) {
  return { tagName: tag, innerText: txt, textContent: txt };
}
function makeRow(cells) {
  return {
    tagName: 'TR',
    cells,
    querySelectorAll(sel) { return sel === 'th,td' ? cells : []; },
  };
}
function makeTable(head, body) {
  const theadRows = head.map(r => makeRow(r.map(c => makeCell('TH', c))));
  const tbodyRows = body.map(r => makeRow(r.map(c => makeCell('TD', c))));
  const allRows = theadRows.concat(tbodyRows);
  return {
    tagName: 'TABLE',
    querySelectorAll(sel) {
      if (sel === 'thead tr') return theadRows;
      if (sel === 'tbody tr') return tbodyRows;
      if (sel === 'tr') return allRows;
      return [];
    },
  };
}
function makeEl(tag) {
  const el = {
    tagName: tag.toUpperCase(), className: '', innerHTML: '', textContent: '',
    dataset: {}, children: [], parentNode: null, href: '', download: '',
    style: {}, attrs: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    appendChild(c) {
      if (c.parentNode) c.parentNode.children = c.parentNode.children.filter(x => x !== c);
      c.parentNode = this; this.children.push(c); return c;
    },
    insertBefore(n, ref) {
      const i = this.children.indexOf(ref);
      n.parentNode = this;
      if (i >= 0) this.children.splice(i, 0, n); else this.children.push(n);
      return n;
    },
    remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(x => x !== this); },
    click() { clicks.push({ href: this.href, download: this.download }); },
    classList: {
      contains(k) { return el.className.split(/\s+/).includes(k); },
      add(k) { if (!this.contains(k)) el.className = (el.className + ' ' + k).trim(); },
      remove(k) { el.className = el.className.split(/\s+/).filter(x => x && x !== k).join(' '); },
    },
    querySelector(sel) {
      if (sel === 'table') return this._table || null;
      return null;
    },
    querySelectorAll(sel) {
      if (sel === '.tw') return this._tws || [];
      return [];
    },
  };
  return el;
}
const copied = [], blobs = [], clicks = [], revoked = [];
global.window = global;
global.tnCopy = txt => { copied.push(txt); return Promise.resolve(); };
global.Blob = function(parts, opts) { blobs.push({ parts, opts }); this.parts = parts; };
global.URL = {
  createObjectURL(b) { return 'blob:test-' + blobs.length; },
  revokeObjectURL(u) { revoked.push(u); },
};
global.document = {
  createElement: makeEl,
  body: makeEl('body'),
  addEventListener() {},
};
""" + "\n" + tbl.TABLE_JS + "\n" + r'''
const table = makeTable(
  [['项目', '说明', '备注']],
  [
    ['A,1', '含"引号"', '普通'],
    ['B\t2', '多行\n内容', '正常'],
  ]
);
const parent = makeEl('div');
const tw = makeEl('div'); tw.className = 'tw'; tw._table = table;
const emptyTw = makeEl('div'); emptyTw.className = 'tw'; emptyTw._table = null;
parent.appendChild(tw);
parent.appendChild(emptyTw);
parent._tws = [tw, emptyTw];

tblDecorate(parent);
// Idempotent second run must not double-wrap
tblDecorate(parent);
assert.strictEqual(tw.parentNode.className, 'tw-box', 'table .tw must be wrapped in .tw-box');
assert.strictEqual(tw.parentNode.parentNode, parent, 'must not double-wrap');
assert.strictEqual(emptyTw.parentNode, parent, 'empty .tw without table must not be wrapped');
const bar = tw.parentNode.children[0];
assert.strictEqual(bar.className, 'tw-bar');
assert.ok(bar.innerHTML.includes('2 行 × 3 列'), 'meta should show 2 rows x 3 cols: ' + bar.innerHTML);

const tsv = tblTSV(table);
assert.strictEqual(tsv, '项目\t说明\t备注\nA,1\t含"引号"\t普通\nB 2\t多行 内容\t正常');

const csv = tblCSV(table);
assert.strictEqual(csv, '项目,说明,备注\n"A,1","含""引号""",普通\nB\t2,"多行\n内容",正常');

tblExportCSV(table);
assert.strictEqual(blobs.length, 1);
assert.ok(blobs[0].parts[0].startsWith('\uFEFF'), 'CSV blob must start with UTF-8 BOM');
assert.ok(clicks.length === 1 && clicks[0].download.endsWith('.csv'), 'should trigger .csv download');
console.log('TABLE_OK');
'''
        res = subprocess.run(["node", "-e", driver], text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("TABLE_OK", res.stdout)


class RingCompactTest(unittest.TestCase):
    def test_ring_compact_css_and_js_syntax(self):
        import tower_app.features.web.chat.mirror_ui_ring as ring
        res = subprocess.run(["node", "--check", "-"], input=ring.RING_JS, text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        for token in (".ctx-act", ".ctx-cmp", ".ctx-cmp.arm", "width:auto!important", "min-height:40px"):
            self.assertIn(token, ring.RING_CSS)

    def test_ring_compact_runtime_gating_double_click_and_poll_stability(self):
        import tower_app.features.web.chat.mirror_ui_ring as ring
        driver = r"""
const assert = require('assert');
let hooks = [], mounts = [], P = 'w1:p9', LAST = {}, pollCalls = 0;
function poll() { pollCalls++; }
const sayEl = { dataset: { tok: 'csrf-tok' } };
const chatEl = { dataset: { sendRuntime: 'claude', sendIdentity: 'ident-1' } };
const msgEl = { textContent: '' };
const txtEl = { value: '草稿不动' };
let htmlWrites = 0;
const listeners = {};
const ringEl = {
  hidden: false, className: 'ctxr', dataset: { d: JSON.stringify({ pct: 80, used: 160000, win: 200000, model: 'Opus' }) },
  _html: '',
  get innerHTML() { return this._html; },
  set innerHTML(v) { htmlWrites++; this._html = String(v); },
  classList: {
    set: new Set(),
    contains(k) { return this.set.has(k); },
    toggle(k) { if (this.set.has(k)) { this.set.delete(k); return false; } this.set.add(k); return true; },
    remove(k) { this.set.delete(k); },
  },
  setAttribute() {},
  addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
};
function $(id) {
  return { ctxr: ringEl, say: sayEl, chat: chatEl, saymsg: msgEl, txt: txtEl }[id] || null;
}
const fetches = [];
let nextStatus = 202, nextBody = 'accepted';
global.fetch = (url, opts) => {
  fetches.push({ url, opts });
  return Promise.resolve({ status: nextStatus, text: () => Promise.resolve(nextBody) });
};
global.document = { addEventListener() {} };
""" + "\n" + ring.RING_JS + r"""
async function main() {
  mounts.forEach(fn => fn());
  assert.ok(ringEl.innerHTML.includes('data-ctx-cmp="1"'), 'claude should show compact button');
  assert.ok(ringEl.innerHTML.includes('占用较高，建议压缩'), 'pct>=75 should show high usage tip');
  // Repeated identical poll must NOT rewrite innerHTML (prevents click swallowing)
  const w0 = htmlWrites;
  ring({ pct: 80, used: 160000, win: 200000, model: 'Opus' });
  assert.strictEqual(htmlWrites, w0, 'identical poll data must skip innerHTML rewrite');

  // Click 1: arm only, no fetch
  ringEl.classList.set.add('open');
  const cmpTarget = { closest(sel) { return sel === '[data-ctx-cmp]' ? this : (sel === '.ctxc' ? {} : null); } };
  listeners.click.forEach(fn => fn({ target: cmpTarget, stopPropagation() {} }));
  assert.strictEqual(fetches.length, 0, 'first click must only arm');
  assert.ok(ringEl.innerHTML.includes('再点确认压缩'), 'armed label should appear');
  assert.ok(ringEl.classList.contains('open'), 'clicking inside card must keep card open');

  // Click 2: send /compact without touching #txt draft
  listeners.click.forEach(fn => fn({ target: cmpTarget, stopPropagation() {} }));
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(fetches.length, 1);
  assert.strictEqual(fetches[0].url, '/s/w1%3Ap9/send');
  assert.strictEqual(fetches[0].opts.headers['X-Board-Token'], 'csrf-tok');
  assert.strictEqual(fetches[0].opts.headers['X-Send-Identity'], 'ident-1');
  assert.ok(fetches[0].opts.headers['X-Send-Id'].startsWith('cmp-'));
  assert.deepStrictEqual(JSON.parse(fetches[0].opts.body), { text: '/compact' });
  assert.strictEqual(txtEl.value, '草稿不动', 'must not touch user draft');
  assert.ok(!ringEl.classList.contains('open'), '202 should close card');
  assert.ok(msgEl.textContent.includes('/compact'), '202 should show feedback');

  // Error handling on non-202
  nextStatus = 409; nextBody = '会话正在运行';
  listeners.click.forEach(fn => fn({ target: cmpTarget, stopPropagation() {} }));
  listeners.click.forEach(fn => fn({ target: cmpTarget, stopPropagation() {} }));
  await new Promise(r => setTimeout(r, 20));
  assert.ok(msgEl.textContent.includes('会话正在运行'), 'error message should surface');

  // Runtime gating: codex / opencode / read-only must hide compact button
  chatEl.dataset.sendRuntime = 'codex';
  ring({ pct: 80, used: 160000, win: 200000, model: 'GPT' });
  assert.ok(!ringEl.innerHTML.includes('data-ctx-cmp'), 'codex must hide compact button');
  chatEl.dataset.sendRuntime = 'agy';
  ring({ pct: 40, used: 80000, win: 200000, model: 'Neon' });
  assert.ok(ringEl.innerHTML.includes('data-ctx-cmp'), 'agy must show compact button');
  assert.ok(ringEl.innerHTML.includes('保留摘要释放空间'), 'pct<75 normal tip');
  delete sayEl.dataset.tok;
  ring({ pct: 40, used: 80000, win: 200000, model: 'Neon' });
  assert.ok(!ringEl.innerHTML.includes('data-ctx-cmp'), 'readonly/no-tok must hide compact button');
  console.log('RING_OK');
}
main().catch(e => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(["node", "-e", driver], text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("RING_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
