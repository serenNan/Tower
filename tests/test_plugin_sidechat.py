"""旁聊插件（tower_plugins/sidechat）测试：清单、只读上下文、模型调用与降级、路由校验与前端多标签/引用/带回交互。"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.core.mirror_plugins as plugins  # noqa: E402


class SidechatManifestTest(unittest.TestCase):
    def test_manifest_parses_and_registers_hooks(self):
        manifest = json.loads((ROOT / "tower_plugins/sidechat/plugin.json").read_text(encoding="utf-8"))
        one = plugins.parse("sidechat", manifest)
        self.assertEqual(one.id, "sidechat")
        self.assertEqual(one.category, "chat")
        self.assertIn(("POST", "/sidechat/ask"), one.routes)
        for hook in ("chat.css", "chat.js", "chat.buttons"):
            self.assertIn(hook, one.provides)

    def test_guest_and_missing_token_hide_button(self):
        from tower_plugins.sidechat import hooks
        self.assertEqual(hooks.chat_buttons({"id": "w1:p1"}, "", False), "")
        self.assertEqual(hooks.chat_buttons({"id": "w1:p1"}, "tok", True), "")
        btn = hooks.chat_buttons({"id": "w1:p1"}, "tok", False)
        self.assertIsInstance(btn, tuple)
        self.assertIn("schOpenBtn", btn[1])


class SidechatBackendTest(unittest.TestCase):
    def test_context_snapshot_formats_and_bounds_turns(self):
        from tower_plugins.sidechat import context as ctx
        pane = {"id": "w1:p9", "name": "#P 调研"}
        msgs = [("me", "你", f"问题 {i}", "") if i % 2 == 0 else ("ai", "AI", f"回答 {i} " + "x" * 600, "") for i in range(16)]
        with mock.patch.object(ctx.sess, "sessions", return_value=[("工作", [pane])]), \
                mock.patch.object(ctx.sess, "transcript_path", return_value=Path("/tmp/fake.jsonl")), \
                mock.patch.object(ctx.sess, "messages", return_value=msgs):
            out = ctx.snapshot("w1:p9")
        self.assertIn("问题 14", out)
        self.assertIn("回答 15", out)
        self.assertLessEqual(len(out), ctx.MAX_CHARS + 64)

    def test_context_snapshot_returns_empty_when_missing(self):
        from tower_plugins.sidechat import context as ctx
        with mock.patch.object(ctx.sess, "sessions", return_value=[]):
            self.assertEqual(ctx.snapshot("w1:missing"), "")
        self.assertEqual(ctx.snapshot(""), "")

    def test_llm_uses_openai_provider_and_logs_without_secrets(self):
        from tower_plugins.sidechat import llm
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            models_file = tmp_p / "models.json"
            log_file = tmp_p / "sidechat.log"
            models_file.write_text(json.dumps({
                "providers": {
                    "wb-local": {
                        "baseUrl": "http://127.0.0.1:9999/v1",
                        "apiKey": "SECRET-TOKEN-99999",
                        "models": [{"id": "demo-flash"}],
                    }
                }
            }), encoding="utf-8")
            fake_resp = io.BytesIO(json.dumps({
                "choices": [{"message": {"content": "精简回答：建议先限长再缓存。"}}]
            }).encode("utf-8"))
            fake_resp.__enter__ = lambda s: s
            fake_resp.__exit__ = lambda *a: False
            captured = {}

            def fake_open(req, timeout=0):
                captured["url"] = req.full_url
                captured["body"] = json.loads(req.data.decode("utf-8"))
                return fake_resp

            env = {
                "TOWER_PI_MODELS": str(models_file),
                "TOWER_SIDECHAT_LOG": str(log_file),
                "TOWER_SMALL_MODEL_FILE": str(tmp_p / "sm-missing.json"),
                "TOWER_SMALL_MODEL_URL": "",
                "TOWER_TODO_DS_URL": "",
            }
            with mock.patch.dict(os.environ, env), mock.patch.object(llm._direct, "open", side_effect=fake_open):
                ans, model = llm.ask("怎么防内存涨？", "主会话上下文", ["选中片段 A"], [{"role": "user", "text": "上轮问"}])
            self.assertEqual(ans, "精简回答：建议先限长再缓存。")
            self.assertEqual(model, "demo-flash")
            self.assertTrue(captured["url"].endswith("/chat/completions"))
            self.assertIn("选中片段 A", json.dumps(captured["body"], ensure_ascii=False))
            log_txt = log_file.read_text(encoding="utf-8")
            self.assertIn("step=ok", log_txt)
            self.assertNotIn("SECRET-TOKEN-99999", log_txt)
            self.assertNotIn("怎么防内存涨", log_txt)

    def test_llm_falls_back_to_claude_print_readonly(self):
        from tower_plugins.sidechat import llm
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            log_file = tmp_p / "sidechat.log"
            env = {
                "TOWER_PI_MODELS": str(tmp_p / "nope.json"),
                "TOWER_SIDECHAT_LOG": str(log_file),
                "TOWER_SMALL_MODEL_FILE": str(tmp_p / "sm-missing.json"),
                "TOWER_SMALL_MODEL_URL": "",
                "TOWER_TODO_DS_URL": "",
            }
            fake_proc = SimpleNamespace(returncode=0, stdout="只读降级回答", stderr="")
            with mock.patch.dict(os.environ, env), mock.patch("subprocess.run", return_value=fake_proc) as run_mock:
                ans, model = llm.ask("测试降级", "", [], [])
            self.assertEqual(ans, "只读降级回答")
            self.assertEqual(model, "claude-cli")
            cmd = run_mock.call_args.args[0]
            self.assertIn("--tools", cmd)
            self.assertIn("", cmd)

    def test_llm_catches_http_exception_and_falls_back(self):
        import http.client
        from tower_plugins.sidechat import llm
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            models_file = tmp_p / "models.json"
            log_file = tmp_p / "sidechat.log"
            models_file.write_text(json.dumps({
                "providers": {"wb-local": {"baseUrl": "http://127.0.0.1:9999/v1", "models": [{"id": "demo-flash"}]}}
            }), encoding="utf-8")
            fake_proc = SimpleNamespace(returncode=0, stdout="断连后降级成功", stderr="")
            env = {
                "TOWER_PI_MODELS": str(models_file),
                "TOWER_SIDECHAT_LOG": str(log_file),
                "TOWER_SMALL_MODEL_FILE": str(tmp_p / "sm-missing.json"),
                "TOWER_SMALL_MODEL_URL": "",
                "TOWER_TODO_DS_URL": "",
            }
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(llm._direct, "open", side_effect=http.client.RemoteDisconnected("closed")), \
                    mock.patch("subprocess.run", return_value=fake_proc):
                ans, model = llm.ask("断连测试", "", [], [])
            self.assertEqual((ans, model), ("断连后降级成功", "claude-cli"))

    def test_web_post_ask_validates_and_returns_json(self):
        from tower_plugins.sidechat import web
        handler = SimpleNamespace(_json=lambda n: {"pane": "w1:p1", "question": "   "}, reply=mock.Mock())
        web.post_ask(handler, "/sidechat/ask", None)
        code, body, ctype = handler.reply.call_args.args
        self.assertEqual((code, ctype), (400, "application/json"))
        self.assertFalse(json.loads(body)["ok"])

        handler2 = SimpleNamespace(
            _json=lambda n: {"pane": "w1:p1", "question": "为什么？", "cites": ["片段1"], "history": [{"role": "user", "text": "旧问"}]},
            reply=mock.Mock(),
        )
        with mock.patch.object(web.context, "snapshot", return_value="主上下文"), \
                mock.patch.object(web.llm, "ask", return_value=("答案文本", "demo-flash")):
            web.post_ask(handler2, "/sidechat/ask", None)
        code2, body2, _ = handler2.reply.call_args.args
        self.assertEqual(code2, 200)
        data = json.loads(body2)
        self.assertTrue(data["ok"])
        self.assertEqual(data["answer"], "答案文本")
        self.assertTrue(data["used_context"])

        handler3 = SimpleNamespace(_json=lambda n: {"pane": "w1:p1", "question": "会报错吗"}, reply=mock.Mock())
        with mock.patch.object(web.context, "snapshot", return_value=""), \
                mock.patch.object(web.llm, "ask", side_effect=RuntimeError("上游不可用")):
            web.post_ask(handler3, "/sidechat/ask", None)
        code3, body3, _ = handler3.reply.call_args.args
        self.assertEqual(code3, 502)
        self.assertIn("上游不可用", json.loads(body3)["error"])


class SidechatFrontendTest(unittest.TestCase):
    def test_ui_css_js_syntax_and_contracts(self):
        from tower_plugins.sidechat import ui
        res = subprocess.run(["node", "--check", "-"], input=ui.JS, text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        for token in ("var(--bg)", "var(--fg)", "var(--line)", "var(--card)", "var(--sunk)", "var(--sel)", "min-height:40px", "tower-voice{visibility:hidden}"):
            self.assertIn(token, ui.CSS)

    def test_ui_multitab_cite_ask_xss_safe_and_bring_back(self):
        from tower_plugins.sidechat import ui
        driver = r"""
const assert = require('assert');
function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', id: '', hidden: false, value: '', disabled: false,
    dataset: {}, style: {}, attrs: {}, children: [], listeners: {}, parentNode: null,
    _text: '', _html: '', scrollTop: 0, scrollHeight: 100,
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = String(v);
      }
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    dispatchEvent(e) { this.dispatch(e.type, e); },
    dispatch(ev, e) { (this.listeners[ev] || []).forEach(fn => fn(e || { target: this, preventDefault(){}, stopPropagation(){} })); },
    focus() { document.activeElement = this; },
    classList: {
      contains(k) { return el.className.split(/\s+/).includes(k); },
      add(k) { if (!this.contains(k)) el.className = (el.className + ' ' + k).trim(); },
      remove(k) { el.className = el.className.split(/\s+/).filter(x => x && x !== k).join(' '); },
      toggle(k, on) { if (on === undefined) on = !this.contains(k); if (on) this.add(k); else this.remove(k); return on; },
    },
    closest(sel) {
      let cur = this;
      while (cur) {
        if (sel === '#schOpenBtn' && cur.id === 'schOpenBtn') return cur;
        if (sel === '.sch-tab' && cur.classList.contains('sch-tab')) return cur;
        if (sel === '.sch-tab-x' && cur.classList.contains('sch-tab-x')) return cur;
        if (sel === '[data-sch-rmcite]' && cur.dataset.schRmcite != null) return cur;
        if (sel === '[data-sch-bring]' && cur.dataset.schBring != null) return cur;
        if (sel === '[data-sch-copy]' && cur.dataset.schCopy != null) return cur;
        if (sel === '[data-sch-act]' && cur.dataset.schAct != null) return cur;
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
      if (this._html.includes('class="sch-tabs"')) {
        const tabs = makeEl('div'); tabs.className = 'sch-tabs';
        const body = makeEl('div'); body.className = 'sch-body';
        const cites = makeEl('div'); cites.className = 'sch-cites';
        const ta = makeEl('textarea'); ta.className = 'sch-ta';
        const send = makeEl('button'); send.className = 'sch-send';
        const st = makeEl('span'); st.className = 'sch-st';
        this._map = { '.sch-tabs': tabs, '.sch-body': body, '.sch-cites': cites, '.sch-ta': ta, '.sch-send': send, '.sch-st': st };
      }
    },
    querySelector(sel) {
      if (this._map && this._map[sel]) return this._map[sel];
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      (function walk(n) {
        for (const c of n.children || []) {
          const cls = (c.className || '').split(/\s+/);
          if (sel === '.sch-tab' && cls.includes('sch-tab')) out.push(c);
          if (sel === '.sch-chip' && cls.includes('sch-chip')) out.push(c);
          if (sel === '.sch-msg' && cls.includes('sch-msg')) out.push(c);
          if (sel === '[data-sch-bring]' && c.dataset && c.dataset.schBring != null) out.push(c);
          walk(c);
        }
      })(this);
      return out;
    },
  };
  return el;
}
const storage = {};
global.localStorage = {
  getItem(k) { return k in storage ? storage[k] : null; },
  setItem(k, v) { storage[k] = String(v); },
};
let P = 'w1:p9', mounts = [], hooks = [], c = makeEl('div');
const sayEl = makeEl('form'); sayEl.id = 'say'; sayEl.dataset.tok = 'csrf-tok';
const txtEl = makeEl('textarea'); txtEl.id = 'txt'; txtEl.value = '';
const openBtn = makeEl('button'); openBtn.id = 'schOpenBtn';
let txtInputEvents = 0;
txtEl.addEventListener('input', () => { txtInputEvents++; });
function $(id) { return { say: sayEl, txt: txtEl, schOpenBtn: openBtn }[id] || null; }
const docListeners = {}, winListeners = {};
global.window = global;
global.window.addEventListener = (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); };
global.Event = function(type) { this.type = type; };
global.AbortController = function() { this.signal = {}; this.abort = () => {}; };
global.document = {
  body: makeEl('body'),
  documentElement: makeEl('html'),
  activeElement: null,
  createElement: makeEl,
  createTextNode(t) { return { nodeType: 3, textContent: String(t), children: [] }; },
  addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  querySelector() { return null; },
  getElementById: $,
};
const fetches = [];
global.fetch = (url, opts) => {
  fetches.push({ url, opts });
  return Promise.resolve({
    ok: true, status: 200,
    json: () => Promise.resolve({ ok: true, answer: '结论 <img onerror=1> 可直接落盘', model: 'demo-flash', used_context: true }),
  });
};
global.tnCopy = () => Promise.resolve();
""" + "\n" + ui.JS + r"""
async function main() {
  mounts.forEach(fn => fn());
  assert.ok(window.tnSideChat && typeof window.tnSideChat.open === 'function', 'should expose window.tnSideChat');
  window.tnSideChat.open('选中代码段 A');
  window.tnSideChat.addCite('选中代码段 B');
  const box = document.body.children.find(x => x.className.includes('sch-panel'));
  assert.ok(box && !box.hidden, 'panel should open');
  assert.strictEqual(box.querySelector('.sch-cites').querySelectorAll('.sch-chip').length, 2, 'should stack 2 cite chips');

  // Send question
  const ta = box.querySelector('.sch-ta');
  ta.value = '这段有隐患吗？';
  box.querySelector('.sch-send').dispatch('click', { target: box.querySelector('.sch-send'), preventDefault(){} });
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(fetches.length, 1);
  assert.strictEqual(fetches[0].url, '/sidechat/ask');
  assert.strictEqual(fetches[0].opts.headers['X-Board-Token'], 'csrf-tok');
  const payload = JSON.parse(fetches[0].opts.body);
  assert.strictEqual(payload.pane, 'w1:p9');
  assert.deepStrictEqual(payload.cites, ['选中代码段 A', '选中代码段 B']);
  const msgs = box.querySelector('.sch-body').querySelectorAll('.sch-msg');
  assert.strictEqual(msgs.length, 2, 'should render user question + AI answer');
  assert.ok(msgs[1].textContent.includes('<img onerror=1>'), 'answer must render literally via textContent (XSS safe)');

  // Bring back to main composer
  const bringBtn = box.querySelector('.sch-body').querySelectorAll('[data-sch-bring]')[0];
  box.dispatch('click', { target: bringBtn, preventDefault(){} });
  assert.ok(txtEl.value.includes('【旁聊结论】') && txtEl.value.includes('可直接落盘'), 'bring back must append to #txt');
  assert.ok(txtInputEvents >= 1, 'should fire input event on #txt');

  // Add second tab & switch pane isolates state
  window.tnSideChat.newTab();
  assert.strictEqual(box.querySelector('.sch-tabs').querySelectorAll('.sch-tab').length, 2, 'should have 2 tabs');
  P = 'w1:other';
  mounts.forEach(fn => fn());
  assert.strictEqual(box.querySelector('.sch-tabs').querySelectorAll('.sch-tab').length, 1, 'other pane should start with 1 fresh tab');
  // Esc ignores IME composing (isComposing / keyCode 229) and closes cleanly on real Esc
  let prevEscCalled = 0;
  window.tnEsc = () => { prevEscCalled++; return false; };
  // Re-wire check via window keydown handler
  assert.ok(window.tnSideChat.isOpen(), 'should still be open before Esc');
  let prevented = false;
  (winListeners.keydown || []).forEach(fn => fn({ key: 'Escape', isComposing: true, preventDefault(){ prevented = true; }, stopImmediatePropagation(){} }));
  assert.ok(window.tnSideChat.isOpen() && !prevented, 'IME composing Esc must not close panel');
  (winListeners.keydown || []).forEach(fn => fn({ key: 'Escape', isComposing: false, keyCode: 27, preventDefault(){ prevented = true; }, stopImmediatePropagation(){} }));
  assert.ok(!window.tnSideChat.isOpen() && prevented, 'real Esc must close panel');

  // Abort race: aborting req1 while req2 is in flight must not clear req2 busy state
  let resolveReq2;
  let callN = 0;
  global.fetch = () => {
    callN++;
    if (callN === 1) return new Promise((_, rej) => setTimeout(() => rej(Object.assign(new Error('aborted'), { name: 'AbortError' })), 15));
    return new Promise(res => { resolveReq2 = () => res({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, answer: '第二次结果', model: 'm2', used_context: false }) }); });
  };
  window.tnSideChat.open();
  ta.value = '第一次慢问';
  box.querySelector('.sch-send').dispatch('click', { target: box.querySelector('.sch-send'), preventDefault(){} });
  window.tnSideChat.close(); // aborts req1
  window.tnSideChat.open();
  ta.value = '第二次快问';
  box.querySelector('.sch-send').dispatch('click', { target: box.querySelector('.sch-send'), preventDefault(){} });
  await new Promise(r => setTimeout(r, 30)); // req1 abort rejects while req2 is still flying
  assert.strictEqual(box.querySelector('.sch-send').disabled, true, 'old aborted request must not clear new busy state');
  resolveReq2();
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(box.querySelector('.sch-send').disabled, false, 'req2 completion should clear busy state');

  console.log('SIDECHAT_UI_OK');
}
main().catch(e => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(["node", "-e", driver], text=True, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("SIDECHAT_UI_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
