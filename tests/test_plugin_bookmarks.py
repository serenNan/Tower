"""测试消息书签插件（tower_plugins/bookmarks）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "skills/central-hub/scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_plugins.bookmarks import hooks, store, web


class _FakeHandler:
    def __init__(self, body):
        self._body = body

    def _json(self, _limit):
        return self._body

    def reply(self, code, body, ctype):
        return code, json.loads(body), ctype


class TestBookmarksStoreAndWeb(unittest.TestCase):
    def test_toggle_note_persistence_and_preview_log_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "bm.log"
            expected_store = log_path.with_suffix(".json")
            with mock.patch.dict(os.environ, {"TOWER_BOOKMARKS_LOG": str(log_path)}):
                self.assertEqual(store.list_items("w1:p1"), [])

                on, items = store.toggle_item(
                    "w1:p1",
                    "msg-ai-1",
                    turn_id="msg-me-1",
                    role="ai",
                    snippet="最终方案：左侧金色刻度配顶栏浮窗",
                    time_label="12:00",
                )
                self.assertTrue(on)
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["turn_id"], "msg-me-1")
                self.assertTrue(expected_store.is_file())
                self.assertTrue(log_path.is_file())
                # 日志不得泄露消息正文
                self.assertNotIn("最终方案", log_path.read_text(encoding="utf-8"))

                ok, items = store.set_note("w1:p1", "msg-ai-1", "  方案定稿  ")
                self.assertTrue(ok)
                self.assertEqual(items[0]["note"], "方案定稿")
                self.assertEqual(store.list_items("w1:p1")[0]["note"], "方案定稿")

                # 再次 toggle 移除书签，且空列表自动清理该 pane 键
                on2, items2 = store.toggle_item("w1:p1", "msg-ai-1")
                self.assertFalse(on2)
                self.assertEqual(items2, [])
                self.assertEqual(json.loads(expected_store.read_text(encoding="utf-8")), {})

    def test_store_limits_corrupt_ts_json_log_collision_and_write_error_500(self):
        with tempfile.TemporaryDirectory() as td:
            # 1) TOWER_BOOKMARKS_LOG 误配 .json 后缀时，存储路径自动区分不互写
            bad_log = Path(td) / "bm.json"
            with mock.patch.dict(os.environ, {"TOWER_BOOKMARKS_LOG": str(bad_log)}):
                self.assertNotEqual(store._log_path(), store._store_path())
                self.assertTrue(str(store._store_path()).endswith(".store.json"))

            # 2) 损坏的非数字 ts 不抛 ValueError + 单会话 MAX_PER_PANE 裁剪 + 跨会话 MAX_PANES LRU 淘汰
            log_path = Path(td) / "bm2.log"
            store_path = log_path.with_suffix(".json")
            store_path.write_text(
                json.dumps({"w1:p1": [{"id": "m0", "role": "ai", "snippet": "old", "ts": "not-a-num"}]}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TOWER_BOOKMARKS_LOG": str(log_path)}):
                items = store.list_items("w1:p1")
                self.assertEqual(items[0]["ts"], 0)
                with mock.patch.object(store, "MAX_PER_PANE", 3), mock.patch.object(store, "MAX_PANES", 2):
                    for i in range(5):
                        store.toggle_item("w1:p1", f"m{i}", snippet=f"s{i}")
                    self.assertEqual(len(store.list_items("w1:p1")), 3)
                    store.toggle_item("w1:p2", "p2m1", snippet="a")
                    store.toggle_item("w1:p3", "p3m1", snippet="b")
                    raw = json.loads(store_path.read_text(encoding="utf-8"))
                    self.assertLessEqual(len(raw), 2)

                # 3) 日志超过上限自动轮转
                log_path.write_bytes(b"x" * (store.LOG_MAX_BYTES + 100))
                store._log("run1", "test", "ok=1")
                self.assertLess(log_path.stat().st_size, store.LOG_MAX_BYTES)

                # 4) 磁盘写失败返回 HTTP 500
                with mock.patch.object(store, "_write_all", side_effect=OSError("disk full")):
                    code, payload, _ = web.post_toggle(_FakeHandler({"pane": "w1:p1", "id": "m9"}), "/bookmarks/toggle", None)
                    self.assertEqual(code, 500)
                    self.assertFalse(payload["ok"])

    def test_web_routes_validation_and_contracts(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TOWER_BOOKMARKS_LOG": str(Path(td) / "bm.log")}):
                code, _, _ = web.post_list(_FakeHandler({}), "/bookmarks/list", None)
                self.assertEqual(code, 400)
                code, _, _ = web.post_toggle(_FakeHandler({"pane": "w1:p1"}), "/bookmarks/toggle", None)
                self.assertEqual(code, 400)
                code, payload, _ = web.post_toggle(
                    _FakeHandler({"pane": "w1:p1", "id": "m2", "turn_id": "m1", "role": "ai", "snippet": "关键结论"}),
                    "/bookmarks/toggle",
                    None,
                )
                self.assertEqual(code, 200)
                self.assertTrue(payload["bookmarked"])
                code, payload, _ = web.post_note(_FakeHandler({"pane": "w1:p1", "id": "m2", "note": "根因结论"}), "/bookmarks/note", None)
                self.assertEqual(code, 200)
                self.assertEqual(payload["items"][0]["note"], "根因结论")
                code, _, _ = web.post_note(_FakeHandler({"pane": "w1:p1", "id": "missing", "note": "x"}), "/bookmarks/note", None)
                self.assertEqual(code, 404)
                code, payload, _ = web.post_list(_FakeHandler({"pane": "w1:p1"}), "/bookmarks/list", None)
                self.assertEqual(code, 200)
                self.assertEqual(len(payload["items"]), 1)

        self.assertEqual(hooks.chat_buttons("w1:p1", "", False), "")
        self.assertEqual(hooks.chat_buttons("w1:p1", "tok", True), "")
        order, html = hooks.chat_buttons("w1:p1", "tok", False)
        self.assertEqual(order, 17)
        self.assertIn("bmOpenBtn", html)

        manifest = json.loads((ROOT / "tower_plugins/bookmarks/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "bookmarks")
        self.assertIn("POST /bookmarks/list", manifest["routes"])
        self.assertIn("POST /bookmarks/toggle", manifest["routes"])
        self.assertIn("POST /bookmarks/note", manifest["routes"])
        css = hooks.chat_css()
        js = hooks.chat_js()
        self.assertIn('.qrb button[data-bm="1"][data-i]::before', css)
        self.assertIn("height:40px;min-height:40px", css)
        self.assertIn(".bm-row-main{min-height:40px", css)
        self.assertIn("font-size:16px", css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("bmWrapJump", js)
        self.assertIn("bmIsEligibleBubble", js)
        self.assertIn("loadUntil", js)

    def test_ui_rail_highlight_tooltip_and_popover_in_node(self):
        if not shutil.which("node"):
            self.skipTest("需要 node")
        js = hooks.chat_js()
        script = (
            "const assert=require('node:assert/strict');\n"
            "function makeEl(tag){\n"
            "  const cls=new Set(),ls={};\n"
            "  return {\n"
            "    tagName:tag,id:'',value:'',hidden:false,textContent:'',innerHTML:'',title:'',dataset:{},style:{},children:[],"
            "    parentNode:null,firstChild:null,\n"
            "    classList:{add(...a){a.forEach(x=>cls.add(x))},remove(...a){a.forEach(x=>cls.delete(x))},"
            "      toggle(k,v){const on=v===undefined?!cls.has(k):!!v;on?cls.add(k):cls.delete(k);return on},contains(k){return cls.has(k)}},\n"
            "    setAttribute(){},focus(){},scrollIntoView(){},getBoundingClientRect(){return {left:200,top:0,width:800,height:500,bottom:46}},\n"
            "    appendChild(n){n.parentNode=this;this.children.push(n);if(!this.firstChild)this.firstChild=n;return n},\n"
            "    insertBefore(n){n.parentNode=this;this.children.unshift(n);this.firstChild=n;return n},\n"
            "    addEventListener(t,fn){(ls[t]||(ls[t]=[])).push(fn)},\n"
            "    dispatchEvent(ev){ev.preventDefault=()=>{};ev.stopImmediatePropagation=()=>{};ev.stopPropagation=()=>{};(ls[ev.type]||[]).forEach(fn=>fn.call(this,ev))},\n"
            "    querySelector(sel){if(sel===':scope > .bm-foot')return this.children.find(c=>c.className==='bm-foot')||null;return this._map&&this._map[sel]||null},\n"
            "    querySelectorAll(sel){return this._all&&this._all[sel]||[]}\n"
            "  };\n"
            "}\n"
            "global.window=global;global.window.innerWidth=1200;global.window.addEventListener=()=>{};\n"
            "const mainEl=makeEl('div'),cwEl=makeEl('div'),chatEl=makeEl('div'),railEl=makeEl('div'),qrtEl=makeEl('div'),qaEl=makeEl('span');\n"
            "const openBtn=makeEl('button'),badgeEl=makeEl('span');\n"
            "qrtEl._map={'.qa':qaEl};qaEl.hidden=true;\n"
            "const tick0=makeEl('button'),tick1=makeEl('button');\n"
            "railEl._all={'button':[tick0,tick1]};\n"
            "cwEl._map={'.qrb':railEl};chatEl.parentNode=cwEl;\n"
            "const me0=makeEl('div');me0.classList.add('b','me');me0.dataset.id='me-0';\n"
            "const ai0=makeEl('div');ai0.classList.add('b','ai');ai0.dataset.id='ai-0';ai0.previousElementSibling=me0;\n"
            "const thk0=makeEl('div');thk0.classList.add('b','ai','thk');thk0.dataset.id='thk-0';\n"
            "const agt0=makeEl('div');agt0.classList.add('b','ai','agt');agt0.dataset.id='agt-0';\n"
            "chatEl.children=[me0,ai0,thk0,agt0];chatEl._all={'[data-id]':[me0,ai0,thk0,agt0]};\n"
            "const qdEl=makeEl('div'),qd0=makeEl('button'),qd1=makeEl('button');qdEl._all={'button':[qd0,qd1]};\n"
            "const listBox=makeEl('div'),cntBox=makeEl('span'),noteBar=makeEl('div'),noteInp=makeEl('input'),clsBtn=makeEl('button'),okBtn=makeEl('button'),noBtn=makeEl('button');\n"
            "mainEl._map={};\n"
            "const _origApp=mainEl.appendChild.bind(mainEl);\n"
            "mainEl.appendChild=(n)=>{if(n&&n.id)mainEl._map['#'+n.id]=n;return _origApp(n)};\n"
            "let qdOpen=false,hasOverlay=false;\n"
            "global.document={body:{dataset:{csrf:'tok-1'},classList:{contains:()=>false}},"
            "  querySelector:(s)=>s==='.qrt'?qrtEl:(s==='.qd'?(qdOpen?qdEl:null):(hasOverlay?{}:null)),"
            "  querySelectorAll:()=>[],"
            "  createElement:(tag)=>{const e=makeEl(tag);e._map={'.bm-list':listBox,'#bmPopCnt':cntBox,'.bm-note-bar':noteBar,'#bmNoteInp':noteInp,'.bm-cls':clsBtn,'.bm-note-ok':okBtn,'.bm-note-no':noBtn};return e}};\n"
            "global.$=(id)=>id==='main'?mainEl:(id==='chat'?chatEl:(id==='bmOpenBtn'?openBtn:(id==='bmBadge'?badgeEl:null)));\n"
            "global.P='w1:p1';global.mounts=[];global.hooks=[];global.c=chatEl;\n"
            "global.qlist=()=>[{id:'me-0'},{id:'me-1'}];\n"
            "global.qrail=()=>{};\n"
            "global.qdir=()=>{qdOpen=true};\n"
            "global.qpaint=()=>({rown:'第 1 / 2 轮'});\n"
            "let listResolver=null;\n"
            "global.fetch=(url,opts)=>{\n"
            "  if(url==='/bookmarks/list')return new Promise(res=>{listResolver=res});\n"
            "  return Promise.resolve({ok:true,json:()=>Promise.resolve({ok:true,bookmarked:true,items:[{id:'ai-0',turn_id:'me-0',role:'ai',snippet:'关键结论',note:'方案定稿',time:'12:00'}]})});\n"
            "};\n"
            + js
            + "\nasync function run(){\n"
            "  global.mounts.forEach(fn=>fn());\n"
            "  // 白名单过滤：thk 和 agt 气泡不得被挂书签栏\n"
            "  assert.equal(thk0.children.length,0);\n"
            "  assert.equal(agt0.children.length,0);\n"
            "  // 未打标/无备注气泡的 .bm-foot 不带 bm-note（电脑端脱离文档流零占位）\n"
            "  assert.equal(me0.children[0].classList.contains('bm-note'),false);\n"
            "  assert.equal(ai0.children[0].classList.contains('bm-note'),false);\n"
            "  // 模拟慢 list 在后返回，但期间已触发 toggle：新状态不得被旧 list 覆写\n"
            "  const bmBtn=ai0.children[0].children[1];\n"
            "  bmBtn.dispatchEvent({type:'click'});\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  assert.equal(window.tnBookmarks.count(),1);\n"
            "  listResolver({ok:true,json:()=>Promise.resolve({ok:true,items:[]})});\n"
            "  await new Promise(r=>setTimeout(r,20));\n"
            "  assert.equal(window.tnBookmarks.count(),1);\n"
            "  assert.equal(badgeEl.textContent,'1');\n"
            "  assert.equal(ai0.classList.contains('bm-on'),true);\n"
            "  assert.equal(ai0.children.length,1);\n"
            "  assert.equal(ai0.children[0].classList.contains('bm-note'),true);\n"
            "  assert.equal(me0.children.length,1);\n"
            "  assert.equal(me0.children[0].classList.contains('bm-note'),false);\n"
            "  // 接旧消息时核心只叫登记过的函数：书签行要能这样补上，否则上滚会一抽一抽\n"
            "  me0.children.length=0;window.tnRowDeco.forEach(f=>f());\n"
            "  assert.equal(me0.children.length,1);assert.equal(me0.children[0].className,'bm-foot');\n"
            "  // 左侧刻度条与动态打开的 .qd 提问目录均应亮金色 data-bm='1'\n"
            "  assert.equal(tick0.dataset.bm,'1');\n"
            "  assert.equal(tick1.dataset.bm,undefined);\n"
            "  global.qdir();\n"
            "  assert.equal(qd0.dataset.bm,'1');\n"
            "  assert.equal(qd1.dataset.bm,undefined);\n"
            "  // 悬停左侧第 0 轮刻度时，qpaint 应向 .qrt .qa 注入书签备注\n"
            "  global.qpaint(0,global.qlist());\n"
            "  assert.equal(qaEl.hidden,false);\n"
            "  assert.match(qaEl.textContent,/书签 · 方案定稿/);\n"
            "  // 上层弹层打开时，tnEsc 不得越级关闭书签浮窗\n"
            "  window.tnBookmarks.open();\n"
            "  hasOverlay=true;\n"
            "  assert.equal(window.tnEsc({key:'Escape',target:mainEl,preventDefault(){},stopImmediatePropagation(){}}),false);\n"
            "  assert.equal(window.tnBookmarks.isOpen(),true);\n"
            "  hasOverlay=false;\n"
            "  assert.equal(window.tnEsc({key:'Escape',target:mainEl,preventDefault(){},stopImmediatePropagation(){}}),true);\n"
            "  assert.equal(window.tnBookmarks.isOpen(),false);\n"
            "  // 切会话时清空旧书签状态\n"
            "  global.P='w1:p2';global.mounts.forEach(fn=>fn());\n"
            "  assert.equal(window.tnBookmarks.count(),0);\n"
            "  console.log('OK');process.exit(0);\n"
            "}\n"
            "run().catch(e=>{console.error(e);process.exit(1)});\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")
        css = hooks.chat_css()
        self.assertIn("@media (min-width:601px) and (hover:hover) and (pointer:fine)", css)
        self.assertIn(".chat>.b:not(.me)>.bm-foot:not(.bm-note)", css)
        self.assertIn("position:absolute;right:4px;bottom:0", css)
        self.assertIn("padding-right:8px", css)


if __name__ == "__main__":
    unittest.main()
