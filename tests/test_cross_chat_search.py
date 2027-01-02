"""test_cross_chat_search.py — 跨活跃与停放会话搜索：后端索引、多词、角色/范围筛选、脱敏、路由、前端命令面板与直达定位。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_SCRIPTS = str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

from tower_plugins.chat_search import cross, search, web


class _FakeHandler:
    def __init__(self):
        self.resp = None

    def reply(self, code, body, ctype):
        self.resp = (code, body, ctype)
        return self.resp


def _write_transcript(path, entries):
    lines = []
    for role, text, ts in entries:
        if role == "me":
            lines.append(json.dumps({"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}, ensure_ascii=False))
        else:
            lines.append(json.dumps({
                "type": "assistant",
                "timestamp": ts,
                "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
            }, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class CrossChatSearchTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.log = self.root / "chat-search.log"
        self.t1 = self.root / "s1.jsonl"
        self.t2 = self.root / "s2.jsonl"
        _write_transcript(self.t1, [
            ("me", "大批量导出报表超过 30 秒就超时了，查一下原因", "2027-01-02T01:10:00Z"),
            ("ai", "查到了：全量写内存导致导出超时，改成流式分批写出后 4 秒完成", "2027-01-02T01:11:00Z"),
            ("me", "顺便给导出加上失败重试保护", "2027-01-02T01:12:00Z"),
        ])
        _write_transcript(self.t2, [
            ("me", "统一外部接口超时后的重试策略", "2027-01-02T02:00:00Z"),
            ("ai", "已收敛为指数退避，并脱敏 " + "sk-" + "ant-api03-" + "0" * 24, "2027-01-02T02:01:00Z"),
        ])
        self.panes = [
            ("工作", [
                {"id": "w1:p1", "task_id": "A", "title": "导出超时排查", "company": "示例组", "agent": "claude", "_path": str(self.t1)},
                {"id": "w1:p2", "task_id": "B", "title": "接口重试策略", "company": "", "agent": "claude", "_path": str(self.t2)},
            ])
        ]
        # 构造一条假的停放记录目录
        self.park_dir = self.root / "parking"
        self.park_id = "11111111-2222-3333-4444-555555555555"
        rec_dir = self.park_dir / self.park_id
        rec_dir.mkdir(parents=True)
        self.park_doc = rec_dir / "handover.md"
        self.park_doc.write_text("# 旧版月度对账\n\n跨月退款未计入导出统计，超时脚本已留档。\n", encoding="utf-8")

        self.env_patch = mock.patch.dict(os.environ, {"TOWER_CHAT_SEARCH_LOG": str(self.log)})
        self.env_patch.start()
        with search._CACHE_LOCK:
            search._PARSED_CACHE.clear()
        with cross._PARK_LOCK:
            cross._PARK_CACHE.clear()

    def tearDown(self):
        self.env_patch.stop()
        self.td.cleanup()

    def _fake_park_store(self):
        store = SimpleNamespace()
        store.DOC_NAME = "handover.md"
        store.record_dir = lambda pid: self.park_dir / pid
        store.list_all = lambda: [{"id": self.park_id, "created": "2026-12-26T14:20:00"}]
        store.load = lambda pid: (
            {"created": "2026-12-26T14:20:00", "task": {"id": "D", "title": "旧版月度对账", "company": "账务组"}},
            "跨月退款未计入导出统计，超时脚本已留档。",
            self.park_doc,
        )
        return store

    def test_query_all_live_and_parked_with_multi_token_and_filters(self):
        with mock.patch.object(cross.sess, "sessions", return_value=self.panes), \
             mock.patch.object(search.sess, "transcript_path", side_effect=lambda p: p["_path"]), \
             mock.patch.object(cross, "_park_store", return_value=self._fake_park_store()):
            # 1) 全部：同时命中活跃与停放
            res = cross.query_all("超时")
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["live_total"], 3)
            self.assertEqual(res["park_total"], 1)
            kinds = {h["kind"] for h in res["hits"]}
            self.assertEqual(kinds, {"live", "park"})
            park_hit = [h for h in res["hits"] if h["kind"] == "park"][0]
            self.assertEqual(park_hit["park_id"], self.park_id)
            self.assertIn("超时", park_hit["snippet"])

            # 2) 多词同时命中（空格隔开）
            res_multi = cross.query_all("导出 重试")
            self.assertEqual(res_multi["live_total"], 1)
            self.assertEqual(res_multi["park_total"], 0)
            self.assertEqual(res_multi["hits"][0]["pane"], "w1:p1")

            # 3) 仅停放筛选
            res_park = cross.query_all("退款", scope="park")
            self.assertEqual(res_park["live_total"], 0)
            self.assertEqual(res_park["park_total"], 1)

            # 4) 按角色筛选（我说 / 助手）不混入停放记录
            res_me = cross.query_all("超时", scope="all", role="me")
            self.assertEqual(res_me["park_total"], 0)
            self.assertTrue(all(h["role"] == "me" for h in res_me["hits"]))

            res_ai = cross.query_all("流式", scope="live", role="ai")
            self.assertEqual(res_ai["live_total"], 1)
            self.assertEqual(res_ai["hits"][0]["role"], "ai")

            # 5) 脱敏校验：密钥绝不出现在摘录中
            res_sec = cross.query_all("退避")
            self.assertEqual(res_sec["live_total"], 1)
            self.assertNotIn("ant-api03-0000", res_sec["hits"][0]["snippet"])

            # 6) 日志不落用户查询原文
            log_text = self.log.read_text(encoding="utf-8")
            self.assertIn("step=query_all", log_text)
            self.assertNotIn("退款", log_text)

    def test_park_store_unavailable_degrades_gracefully(self):
        with mock.patch.object(cross.sess, "sessions", return_value=self.panes), \
             mock.patch.object(search.sess, "transcript_path", side_effect=lambda p: p["_path"]), \
             mock.patch.object(cross, "_park_store", return_value=None):
            res = cross.query_all("超时")
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["live_total"], 1)
            self.assertEqual(res["park_total"], 0)

    def test_park_plugin_disabled_skips_parked_records(self):
        with mock.patch.object(cross.mirror_features, "enabled", return_value=False):
            self.assertIsNone(cross._park_store())

    def test_route_get_query_all_and_manifest(self):
        h = _FakeHandler()
        h.path = "/chat-search/all?q=%E8%B6%85%E6%97%B6&scope=live&role=me&limit=10"
        with mock.patch.object(cross, "query_all", return_value={"ok": True, "total": 1, "live_total": 1, "park_total": 0, "hits": [], "truncated": False}) as m:
            # 模拟 mirror_routes_get 传入已去 query 的 path，完整 URL 在 handler.path 上
            code, body, _ = web.get_query_all(h, "/chat-search/all", None)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        m.assert_called_once_with("超时", scope="live", role="me", limit="10")

        # 非 ASCII 数字 limit（如 ²）不应抛 500
        h2 = _FakeHandler()
        h2.path = "/chat-search/all?q=%E8%B6%85%E6%97%B6&limit=%C2%B2"
        with mock.patch.object(cross.sess, "sessions", return_value=[]), \
             mock.patch.object(cross, "_park_store", return_value=None):
            code2, body2, _ = web.get_query_all(h2, "/chat-search/all", None)
        self.assertEqual(code2, 200)
        self.assertTrue(json.loads(body2)["ok"])

        manifest = json.loads((Path(cross.__file__).resolve().parent / "plugin.json").read_text(encoding="utf-8"))
        self.assertIn("GET /chat-search/all", manifest["routes"])

    def test_palette_cross_search_and_jump_behavior(self):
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
    click() { this.dispatch('click', { target: this, preventDefault(){}, stopPropagation(){} }); },
    focus() {}, blur() {}, scrollIntoView() {},
    closest(sel) {
      let cur = this;
      while (cur) {
        if (sel.startsWith('.') && cur.className.split(/\s+/).includes(sel.slice(1))) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = n => {
        for (const c of n.children || []) {
          if (sel.startsWith('.') && (c.className || '').split(/\s+/).includes(sel.slice(1))) out.push(c);
          else if (sel.startsWith('[data-ms]') && c.dataset && c.dataset.ms) out.push(c);
          else if (sel.startsWith('[data-mr]') && c.dataset && c.dataset.mr) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    get textContent() { return this._text + this.children.map(c => c.textContent).join(''); },
    set textContent(v) { this._text = String(v); this.children = []; },
    get innerHTML() { return this._html; },
    set innerHTML(v) {
      this._html = String(v); this.children = [];
      if (this.className === 'tnp' && this._html.includes('tnp-q')) {
        const q = makeEl('input'); q.className = 'tnp-q';
        const clr = makeEl('button'); clr.className = 'tnp-clr';
        const tabs = makeEl('div'); tabs.className = 'tnp-tabs';
        const sub = makeEl('div'); sub.className = 'tnp-sub'; sub.hidden = true;
        const list = makeEl('ul'); list.className = 'tnp-list';
        const cnt = makeEl('span'); cnt.className = 'tnp-cnt';
        [q, clr, tabs, sub, list, cnt].forEach(c => this.appendChild(c));
      }
    }
  };
  return el;
}
const body = makeEl('body');
const store = {};
const navCalls = [];
const jumpCalls = [];
global.window = global;
global.self = global;
global.top = global;
global.location = { origin: 'http://127.0.0.1:8792', href: 'http://127.0.0.1:8792/s/w1%3Ap9' };
global.P = 'w1:p9';
global.localStorage = { getItem: k => store[k] || null, setItem: (k, v) => { store[k] = String(v); } };
global.document = {
  body, documentElement: { dataset: {} }, activeElement: null,
  createElement: makeEl,
  createTextNode: t => ({ textContent: String(t), children: [] }),
  querySelectorAll: () => [], querySelector: () => null,
  getElementById: () => null
};
global.addEventListener = () => {};
global.towerReminderNavigate = u => navCalls.push(u);
global.tnChatSearchJump = (bid, q) => jumpCalls.push([bid, q]);
const fetched = [];
global.fetch = async (u) => {
  fetched.push(u);
  if (u === '/palette/m') return { ok: true, status: 200, json: async () => [{ pane: 'w1:p1', id: 'A', title: '导出排查', company: '', color: '#0f0', status: '空闲' }] };
  if (u.startsWith('/chat-search/all')) {
    return {
      ok: true, status: 200,
      json: async () => ({
        ok: true, total: 2, live_total: 1, park_total: 1, truncated: false,
        hits: [
          { kind: 'live', pane: 'w1:p1', task_id: 'A', title: '导出排查', company: '', role: 'me', time: '10:05', bid: 'm-42', snippet: '导出超时报错' },
          { kind: 'park', park_id: '11111111-2222-3333-4444-555555555555', task_id: 'D', title: '旧版对账', company: '', role: 'park', time: '12-26 14:20', snippet: '跨月退款超时' }
        ]
      })
    };
  }
  return { ok: false, status: 404 };
};
eval(process.env.PAL_JS);
async function main() {
  window.tnPalette();
  await new Promise(r => setTimeout(r, 20));
  const box = body.children[0];
  const q = box.querySelector('.tnp-q');
  const list = box.querySelector('.tnp-list');
  q.value = '超时';
  q.dispatch('input');
  await new Promise(r => setTimeout(r, 240));
  assert.ok(fetched.some(u => u.startsWith('/chat-search/all?q=')), 'should fetch cross-chat search');
  const msgRows = list.querySelectorAll('.tnp-row').filter(r => r.className.includes('is-msg'));
  assert.strictEqual(msgRows.length, 2, 'scheme A should append chat hits in all tab');
  // Click live hit -> SPA navigate with csid + csq
  msgRows[0].click();
  assert.deepStrictEqual(navCalls, ['/s/w1%3Ap1?csid=m-42&csq=%E8%B6%85%E6%97%B6']);
  // Reopen & click parked hit -> navigate to /parking?focus=...
  window.tnPalette();
  await new Promise(r => setTimeout(r, 20));
  q.value = '超时';
  q.dispatch('input');
  await new Promise(r => setTimeout(r, 240));
  const msgRows2 = list.querySelectorAll('.tnp-row').filter(r => r.className.includes('is-msg'));
  msgRows2[1].click();
  assert.ok(location.href.includes('/parking?focus=11111111-2222-3333-4444-555555555555'), 'should jump to parked focus url');
  console.log('CROSS_PALETTE_OK');
}
main().catch(e => { console.error(e); process.exit(1); });
"""
        env = dict(os.environ, PAL_JS=js)
        res = subprocess.run(["node", "-e", driver], text=True, capture_output=True, env=env, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("CROSS_PALETTE_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
