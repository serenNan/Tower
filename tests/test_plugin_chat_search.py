"""测试会话内全历史搜索插件（tower_plugins/chat_search）。"""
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

from tower_plugins.chat_search import hooks, search, web


class _FakeHandler:
    def __init__(self, body):
        self._body = body

    def _json(self, _limit):
        return self._body

    def reply(self, code, body, ctype):
        return code, json.loads(body), ctype


class TestChatSearchBackend(unittest.TestCase):
    def setUp(self):
        with search._CACHE_LOCK:
            search._PARSED_CACHE.clear()

    def test_query_matches_all_roles_scopes_multi_tokens_and_masks_private_cmd(self):
        fake_items = [
            ("me", "我", "帮我排查一下跨会话润色的问题", "2026-12-31T01:00:00Z", []),
            ("ai", "助手", "根因已经查清，切会话会中止在途润色。", "2026-12-31T01:01:00Z", []),
            (
                "tools",
                [
                    {
                        "kind": "bash",
                        "arg": "sh launch.sh 18792",
                        "desc": "启动预览",
                        "status": "ok",
                        "out": {"head": ["READY port 18792"], "tail": []},
                    },
                    {
                        "kind": "bash",
                        "arg": "cat .env",
                        "desc": "读取配置",
                        "status": "ok",
                        "out": {"head": ["TOP_SECRET_MARKER_XYZ"], "tail": []},
                    },
                ],
                "tool-1",
                "2026-12-31T01:02:00Z",
                [],
            ),
            ("me", "我", "好的，润色问题继续验证", "2026-12-31T01:03:00Z", []),
        ]
        pane = {"id": "w1:p1", "agent": "claude"}
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "cs.log"
            with (
                mock.patch.dict(os.environ, {"TOWER_CHAT_SEARCH_LOG": str(log_path)}),
                mock.patch.object(search, "_find_pane", return_value=pane),
                mock.patch.object(search.sess, "transcript_path", return_value="/tmp/fake-chat.jsonl"),
                mock.patch.object(search.mirror_history, "_apart", return_value=True),
                mock.patch.object(search.sess, "_messages", return_value=fake_items),
            ):
                # 全范围搜「润色」命中 3 条（2 me + 1 ai）
                r_all = search.query("w1:p1", "润色", scope="all")
                self.assertTrue(r_all["ok"])
                self.assertEqual(r_all["total"], 3)
                self.assertEqual([h["role"] for h in r_all["hits"]], ["me", "ai", "me"])

                # 仅看我说
                r_me = search.query("w1:p1", "润色", scope="me")
                self.assertEqual(r_me["total"], 2)
                self.assertTrue(all(h["role"] == "me" for h in r_me["hits"]))

                # 仅看回复（含折叠工具输出）
                r_tool = search.query("w1:p1", "18792", scope="ai")
                self.assertEqual(r_tool["total"], 1)
                self.assertEqual(r_tool["hits"][0]["role"], "tools")
                self.assertTrue(r_tool["hits"][0]["folded"])

                # 多词 AND 检索（空格分词）
                r_and = search.query("w1:p1", "跨会话 润色", scope="all")
                self.assertEqual(r_and["total"], 1)

                # 敏感命令（.env）输出不得被检索命中
                r_sec = search.query("w1:p1", "TOP_SECRET_MARKER_XYZ", scope="all")
                self.assertEqual(r_sec["total"], 0)
                self.assertTrue(log_path.is_file())
                # 日志不记录搜索正文内容
                self.assertNotIn("TOP_SECRET_MARKER_XYZ", log_path.read_text(encoding="utf-8"))

    def test_query_truncates_to_max_hits_and_keeps_latest(self):
        fake_items = [("ai", "助手", f"第 {i} 条命中词 hello", f"2026-12-31T01:00:{i%60:02d}Z", []) for i in range(250)]
        pane = {"id": "w1:p1", "agent": "claude"}
        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch.dict(os.environ, {"TOWER_CHAT_SEARCH_LOG": str(Path(td) / "cs.log")}),
                mock.patch.object(search, "_find_pane", return_value=pane),
                mock.patch.object(search.sess, "transcript_path", return_value="/tmp/fake.jsonl"),
                mock.patch.object(search.mirror_history, "_apart", return_value=True),
                mock.patch.object(search.sess, "_messages", return_value=fake_items),
            ):
                res = search.query("w1:p1", "HELLO", scope="all")
        self.assertEqual(res["total"], 250)
        self.assertTrue(res["truncated"])
        self.assertEqual(len(res["hits"]), search.MAX_HITS)

    def test_real_jsonl_path_cache_eviction_and_apart_stable_id(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "cs.log"
            # 1) 普通 JSONL 文件读取 + 缓存命中 + 超上限淘汰
            p0 = Path(td) / "s0.jsonl"
            lines = [
                json.dumps({"type": "user", "message": {"role": "user", "content": "排查普通记录里的关键字 alpha"}, "timestamp": "2026-12-31T01:00:00Z"}),
                json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "已定位 alpha 的处理逻辑"}]}, "timestamp": "2026-12-31T01:00:05Z"}),
            ]
            p0.write_text("\n".join(lines) + "\n", encoding="utf-8")
            pane = {"id": "w1:p0", "agent": "claude"}
            with (
                mock.patch.dict(os.environ, {"TOWER_CHAT_SEARCH_LOG": str(log_path)}),
                mock.patch.object(search, "_find_pane", return_value=pane),
                mock.patch.object(search.sess, "transcript_path", return_value=str(p0)),
                mock.patch.object(search.mirror_history, "_apart", return_value=False),
                mock.patch.object(search.mirror_history, "_chain", return_value=str(p0)),
            ):
                r1 = search.query("w1:p0", "alpha", scope="all")
                self.assertEqual(r1["total"], 2)
                with mock.patch.object(search, "_parse", side_effect=AssertionError("should hit cache")):
                    r2 = search.query("w1:p0", "alpha", scope="me")
                self.assertEqual(r2["total"], 1)

            # 2) 验证缓存淘汰上限 <= CACHE_MAX_FILES
            with mock.patch.dict(os.environ, {"TOWER_CHAT_SEARCH_LOG": str(log_path)}):
                for i in range(search.CACHE_MAX_FILES + 4):
                    fp = Path(td) / f"f{i}.jsonl"
                    fp.write_text(lines[0] + "\n", encoding="utf-8")
                    with (
                        mock.patch.object(search, "_find_pane", return_value={"id": f"w1:p{i}", "agent": "claude"}),
                        mock.patch.object(search.sess, "transcript_path", return_value=str(fp)),
                        mock.patch.object(search.mirror_history, "_apart", return_value=False),
                        mock.patch.object(search.mirror_history, "_chain", return_value=str(fp)),
                    ):
                        search.query(f"w1:p{i}", "alpha")
                with search._CACHE_LOCK:
                    self.assertLessEqual(len(search._PARSED_CACHE), search.CACHE_MAX_FILES)

            # 3) ai.apart 会话使用第 5 项稳定 ID 口径（与 mirror_bubbles.message_id 一致）
            apart_pane = {"id": "w1:op1", "agent": "opencode"}
            apart_item = ("ai", "助手", "跨端稳定ID命中测试", "2026-12-31T01:05:00Z", [], "stable-msg-99")
            with (
                mock.patch.dict(os.environ, {"TOWER_CHAT_SEARCH_LOG": str(log_path)}),
                mock.patch.object(search, "_find_pane", return_value=apart_pane),
                mock.patch.object(search.sess, "transcript_path", return_value="opencode:1"),
                mock.patch.object(search.mirror_history, "_apart", return_value=True),
                mock.patch.object(search.sess, "_messages", return_value=[apart_item]),
                mock.patch.object(search.mirror_question_marks.ai, "apart", return_value=True),
            ):
                ra = search.query("w1:op1", "稳定ID")
                expected_id = search.mirror_img.bid("opencode", "stable-msg-99", "")
                self.assertEqual(ra["hits"][0]["id"], expected_id)

    def test_web_validation_and_hooks_contracts(self):
        code, payload, _ = web.post_query(_FakeHandler("bad"), "/chat-search/query", None)
        self.assertEqual(code, 400)
        code, payload, _ = web.post_query(_FakeHandler({"pane": ""}), "/chat-search/query", None)
        self.assertEqual(code, 400)
        with mock.patch.object(web.search, "query", return_value={"ok": True, "total": 1, "hits": [{"id": "b1"}], "truncated": False}) as mq:
            code, payload, _ = web.post_query(_FakeHandler({"pane": "w1:p2", "q": "test", "scope": "me"}), "/chat-search/query", None)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(mq.call_args.kwargs["scope"], "me")

        self.assertEqual(hooks.chat_buttons("w1:p1", "", False), "")
        self.assertEqual(hooks.chat_buttons("w1:p1", "tok", True), "")
        order, html = hooks.chat_buttons("w1:p1", "tok", False)
        self.assertEqual(order, 18)
        self.assertIn("csOpenBtn", html)

        manifest = json.loads((ROOT / "tower_plugins/chat_search/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "chat_search")
        self.assertIn("POST /chat-search/query", manifest["routes"])
        css = hooks.chat_css()
        js = hooks.chat_js()
        self.assertIn(".cs-bar", css)
        self.assertIn("mark.cs-hl", css)
        self.assertIn("width:40px;height:40px", css)
        self.assertIn(".cs-fb{height:40px;min-height:40px", css)
        self.assertIn(".cs-iw input{font-size:16px}", css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("/chat-search/query", js)
        self.assertIn("loadUntil", js)
        self.assertIn("csUnfoldForHit", js)
        self.assertIn("csClearMarks", js)
        self.assertIn("csHasTopOverlay", js)

    def test_ui_open_hotkey_esc_and_unfold_in_node(self):
        if not shutil.which("node"):
            self.skipTest("需要 node")
        js = hooks.chat_js()
        script = (
            "const assert=require('node:assert/strict');\n"
            "function makeEl(tag){\n"
            "  const cls=new Set(),ls={};\n"
            "  const el={\n"
            "    tagName:tag,id:'',value:'',hidden:false,disabled:false,textContent:'',innerHTML:'',\n"
            "    dataset:{},style:{},children:[],parentNode:null,\n"
            "    classList:{add(...a){a.forEach(x=>cls.add(x))},remove(...a){a.forEach(x=>cls.delete(x))},"
            "      toggle(k,v){const on=v===undefined?!cls.has(k):!!v;on?cls.add(k):cls.delete(k);return on},contains(k){return cls.has(k)}},\n"
            "    setAttribute(){},focus(){},select(){},scrollIntoView(){},\n"
            "    getBoundingClientRect(){return {left:200,top:0,width:800,height:500,bottom:46}},\n"
            "    appendChild(n){n.parentNode=this;this.children.push(n);return n},\n"
            "    addEventListener(t,fn){(ls[t]||(ls[t]=[])).push(fn)},\n"
            "    dispatchEvent(ev){ev.preventDefault=()=>ev.defaultPrevented=true;ev.stopImmediatePropagation=()=>{};"
            "      (ls[ev.type]||[]).forEach(fn=>fn(ev))},\n"
            "    querySelector(sel){return this._map&&this._map[sel]||null},\n"
            "    querySelectorAll(sel){return this._all&&this._all[sel]||[]}\n"
            "  };\n"
            "  return el;\n"
            "}\n"
            "const winLs={};\n"
            "global.window=global;global.window.innerWidth=1200;\n"
            "global.window.addEventListener=(t,fn)=>{(winLs[t]||(winLs[t]=[])).push(fn)};\n"
            "const mainEl=makeEl('div'),chatEl=makeEl('div'),openBtn=makeEl('button');\n"
            "mainEl._map={};\n"
            "const _origAppend=mainEl.appendChild.bind(mainEl);\n"
            "mainEl.appendChild=(n)=>{if(n&&n.id)mainEl._map['#'+n.id]=n;return _origAppend(n)};\n"
            "const inpEl=makeEl('input'),cntEl=makeEl('span'),prevEl=makeEl('button'),nextEl=makeEl('button'),clsEl=makeEl('button');\n"
            "const fAll=makeEl('button');fAll.dataset.csSc='all';\n"
            "let inpFocused=0;inpEl.focus=()=>{inpFocused++;global.document.activeElement=inpEl};\n"
            "// 构造跨 .ai 气泡的折叠工具轮次 + .det(pre.f) + <details class='pmd'>\n"
            "const tg1=makeEl('div');tg1.dataset.id='hit-tg';tg1.classList.add('tg','tool-hidden');\n"
            "const midAi=makeEl('div');midAi.classList.add('ai');\n"
            "const tg2=makeEl('div');tg2.classList.add('tg','tool-closed');\n"
            "let turnClicked=0;const sumBtn=makeEl('button');sumBtn.classList.add('tool-summary');\n"
            "sumBtn.click=()=>{turnClicked++;global.document.activeElement=sumBtn};\n"
            "tg2._map={'.tool-summary[aria-expanded=\"false\"]':sumBtn};\n"
            "tg1.nextElementSibling=midAi;midAi.nextElementSibling=tg2;\n"
            "const detBox=makeEl('div');detBox.classList.add('det');\n"
            "const preF=makeEl('pre');preF.classList.add('f');preF.textContent='line5: target-keyword-18792';\n"
            "const allBtn=makeEl('button');allBtn.textContent='显示全部';\n"
            "detBox._map={'pre.f':preF,'[data-all]':allBtn};\n"
            "const toolIt=makeEl('div');toolIt.classList.add('t');toolIt.textContent='line5: target-keyword-18792';toolIt._map={'.det':detBox};\n"
            "const pmd=makeEl('details');pmd.open=false;pmd.textContent='peer target-keyword-18792';\n"
            "tg1._all={'.grp:not(.open)':[],'.t':[toolIt],'details':[pmd]};\n"
            "let hasOverlay=false;\n"
            "global.document={activeElement:null,body:{dataset:{csrf:'tok-1'},classList:{contains:()=>false}},"
            "  querySelector:(sel)=>hasOverlay?{}:null,\n"
            "  createElement:(tag)=>{const e=makeEl(tag);e._map={'#csInp':inpEl,'.cs-cnt':cntEl,'#csPrev':prevEl,'#csNext':nextEl,'#csClose':clsEl};e._all={'[data-cs-sc]':[fAll]};return e}};\n"
            "chatEl._all={'[data-id]':[tg1],'mark.cs-hl':[]};\n"
            "global.$=(id)=>id==='main'?mainEl:(id==='chat'?chatEl:(id==='csOpenBtn'?openBtn:null));\n"
            "global.P='w1:p1';global.mounts=[];global.hooks=[];global.loading=false;\n"
            "let loadCalls=0;\n"
            "global.loadUntil=(id,cb)=>{loadCalls++;cb(tg1)};\n"
            "const reqs=[];\n"
            "global.fetch=(url,opts)=>{reqs.push({url,body:JSON.parse(opts.body)});\n"
            "  return Promise.resolve({ok:true,json:()=>Promise.resolve({ok:true,total:2,truncated:false,hits:[{id:'old-missing',role:'ai',time:'',folded:false},{id:'hit-tg',role:'tools',time:'',folded:true}]})})};\n"
            + js
            + "\nasync function run(){\n"
            "  global.mounts.forEach(fn=>fn());\n"
            "  // 1) main.inert（右侧格子盖满了） 时不劫持 ⌘F\n"
            "  mainEl.inert=true;\n"
            "  let prevented=false;\n"
            "  winLs.keydown.forEach(fn=>fn({metaKey:true,key:'f',preventDefault(){prevented=true},stopImmediatePropagation(){}}));\n"
            "  assert.equal(prevented,false);\n"
            "  assert.equal(window.tnChatSearch.isOpen(),false);\n"
            "  mainEl.inert=false;\n"
            "  // 2) 正常 ⌘F 打开搜索条\n"
            "  winLs.keydown.forEach(fn=>fn({metaKey:true,key:'f',preventDefault(){prevented=true},stopImmediatePropagation(){}}));\n"
            "  assert.equal(prevented,true);\n"
            "  assert.equal(window.tnChatSearch.isOpen(),true);\n"
            "  // 3) 搜索命中跨 .ai 的折叠工具轮次：应展开轮次 + 展开 .det.all + 展开 <details> + 恢复输入框焦点\n"
            "  inpEl.value='target-keyword-18792';inpEl.dispatchEvent({type:'input'});\n"
            "  await new Promise(r=>setTimeout(r,220));\n"
            "  assert.equal(turnClicked,1);\n"
            "  assert.equal(detBox.classList.contains('all'),true);\n"
            "  assert.equal(allBtn.textContent,'收起');\n"
            "  assert.equal(pmd.open,true);\n"
            "  assert.equal(global.document.activeElement,inpEl);\n"
            "  // 4) loading===true 时跳未加载历史，等待 loading 结束后再调 loadUntil（不直接误报失败）\n"
            "  global.loading=true;\n"
            "  prevEl.dispatchEvent({type:'click'});\n"
            "  assert.equal(loadCalls,0);\n"
            "  setTimeout(()=>{global.loading=false},100);\n"
            "  await new Promise(r=>setTimeout(r,260));\n"
            "  assert.equal(loadCalls,1);\n"
            "  // 5) 上层弹层打开时（焦点不在搜条内），Esc 不越级关闭搜条\n"
            "  hasOverlay=true;\n"
            "  winLs.keydown.forEach(fn=>fn({key:'Escape',target:mainEl,preventDefault(){},stopImmediatePropagation(){}}));\n"
            "  assert.equal(window.tnChatSearch.isOpen(),true);\n"
            "  hasOverlay=false;\n"
            "  // 6) 无上层弹层时 Esc 关闭搜索条\n"
            "  const handled=window.tnEsc({key:'Escape',preventDefault(){},stopImmediatePropagation(){}});\n"
            "  assert.equal(handled,true);\n"
            "  assert.equal(window.tnChatSearch.isOpen(),false);\n"
            "  console.log('OK');process.exit(0);\n"
            "}\n"
            "run().catch(e=>{console.error(e);process.exit(1)});\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")


if __name__ == "__main__":
    unittest.main()
