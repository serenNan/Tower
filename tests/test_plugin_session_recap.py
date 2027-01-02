"""test_plugin_session_recap.py — 会话顶部「近期完成」极简浮窗插件单测。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "skills/central-hub/scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_app.features.web.core import mirror_plugins as plugins
from tower_plugins.session_recap import hooks, llm, web


class FakeHandler:
    def __init__(self, body):
        self._body = body
        self.reply_args = None

    def _json(self, limit):
        return self._body

    def reply(self, code, body, ctype):
        self.reply_args = (code, json.loads(body), ctype)
        return self.reply_args


class TestSessionRecapManifestAndUI(unittest.TestCase):
    def test_manifest_and_ui_contracts(self):
        manifest = json.loads((ROOT / "tower_plugins/session_recap/plugin.json").read_text(encoding="utf-8"))
        one = plugins.parse("session_recap", manifest)
        self.assertEqual(one.id, "session_recap")
        self.assertEqual(one.category, "chat")
        self.assertIn(("POST", "/session-recap/run"), one.routes)

        css = hooks.chat_css()
        js = hooks.chat_js()
        self.assertIn(".sr-pop", css)
        self.assertIn("left:50%;transform:translateX(-50%)", css)
        self.assertIn("height:40px", css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("SR_WAIT_MS=10*60*1000", js)
        self.assertIn("X-Board-Token", js)
        self.assertIn("document.body.dataset.csrf", js)
        self.assertIn("e.isComposing||e.keyCode===229", js)
        self.assertIn("srPos()", js)
        self.assertIn(".tn-wl:not([hidden])", js)
        self.assertIn("!window.__shareInit", js)
        self.assertIn("sp.textContent=String", js)
        # 按用户要求：极简只展示近期完成，不含最初目标/目前状态/跳看
        self.assertNotIn("最初目标", js)
        self.assertNotIn("原始诉求", js)
        self.assertNotIn("跳看", js)
        # 顶栏按钮：游客隐藏，登录态返回元组
        self.assertEqual(hooks.chat_buttons({"id": "w1:p1"}, "tok", True), "")
        self.assertEqual(hooks.chat_buttons({"id": "w1:p1"}, "", False), "")
        order, html = hooks.chat_buttons({"id": "w1:p1"}, "tok", False)
        self.assertIsInstance(order, int)
        self.assertIn('id="srOpenBtn"', html)

    def test_js_syntax_and_exports_in_node(self):
        js = hooks.chat_js()
        script = (
            "const assert=require('node:assert/strict');\n"
            "let roCb=null,roObs=[],roDisc=0,moCb=null,moDisc=0;\n"
            "let chatRect={left:371,right:1120,width:749,top:46,bottom:900};\n"
            "let railRect={left:1120,right:1440,width:320,top:0,bottom:900};\n"
            "const hostRect={left:371,right:1440,width:1069,top:0,bottom:900};\n"
            "let wlRect={top:58,bottom:102,height:44};\n"
            "const headRect={top:0,bottom:46,height:46};\n"
            "const mkCls=(init=[])=>{const s=new Set(init);return{add(...a){a.forEach(x=>s.add(x))},remove(...a){a.forEach(x=>s.delete(x))},"
            "toggle(x,f){if(f===undefined){if(s.has(x)){s.delete(x);return false}s.add(x);return true}if(f)s.add(x);else s.delete(x);return !!f},"
            "contains(x){return s.has(x)}}};\n"
            "const mkEl=(tag,cls=[])=>{const evs={};const el={tag,style:{},hidden:true,dataset:{},children:[],classList:mkCls(cls),_map:{},\n"
            "  setAttribute(){},addEventListener(k,fn){(evs[k]??=[]).push(fn)},emit(k,e){(evs[k]||[]).forEach(fn=>fn(e||{}))},\n"
            "  appendChild(c){c.parentNode=el;el.children.push(c);return c},contains(){return false},\n"
            "  querySelector(sel){if(sel==='#srPop')return el.children.find(c=>c.id==='srPop')||null;\n"
            "    if(sel==='.head')return{getBoundingClientRect:()=>headRect};\n"
            "    return el._map[sel]??=mkEl('div');},\n"
            "  getBoundingClientRect:()=>hostRect};return el};\n"
            "const mainEl=mkEl('div',['railon']);mainEl.hidden=false;\n"
            "const chatEl={getBoundingClientRect:()=>chatRect};\n"
            "const railEvs={};const railEl={hidden:false,getBoundingClientRect:()=>railRect,"
            "addEventListener(k,fn){(railEvs[k]??=[]).push(fn)},emit(k,e){(railEvs[k]||[]).forEach(fn=>fn(e||{}))}};\n"
            "const bodyEl={dataset:{csrf:'t1'},classList:mkCls()};\n"
            "let overlayNodes=[];\n"
            "const timers=[];let tid=1;\n"
            "global.setTimeout=(fn,ms)=>{const t={id:tid++,fn,ms,cleared:false};timers.push(t);return t.id};\n"
            "global.clearTimeout=(id)=>{const t=timers.find(x=>x.id===id);if(t)t.cleared=true};\n"
            "global.window=global;global.innerWidth=1440;global.hooks=[];global.mounts=[];global.P='w1:p1';\n"
            "global.f={dataset:{tok:'t1'}};const ss={};global.sessionStorage={getItem(k){return ss[k]||''},setItem(k,v){ss[k]=String(v)}};\n"
            "global.getComputedStyle=(el)=>el&&el._cs?el._cs:{display:'flex',visibility:'visible',opacity:'1'};\n"
            "global.ResizeObserver=class{constructor(cb){roCb=cb}observe(el){roObs.push(el)}disconnect(){roDisc++}};\n"
            "global.MutationObserver=class{constructor(cb){moCb=cb}observe(){}disconnect(){moDisc++}};\n"
            "global.document={body:bodyEl,hidden:false,createElement:mkEl,addEventListener(){},\n"
            "  querySelector(){return null},\n"
            "  querySelectorAll(sel){if(sel.includes('.tn-wl'))return[{getBoundingClientRect:()=>wlRect}];\n"
            "    return overlayNodes.filter(n=>sel.includes(n.match));}};\n"
            "global.$=(id)=>id==='main'?mainEl:(id==='chat'?chatEl:(id==='rail'?railEl:null));\n"
            + js
            + "\nassert.equal(typeof window.tnSessionRecap.open,'function');\n"
            "assert.equal(typeof window.tnSessionRecap.close,'function');\n"
            "assert.equal(window.tnSessionRecap.waitMs,600000);\n"
            "assert.equal(window.tnSessionRecap.autoMs,9000);\n"
            "mounts.forEach(fn=>fn());\n"
            "assert.ok(roObs.includes(chatEl)&&roObs.includes(railEl),'ResizeObserver observes #chat and #rail');\n"
            "const pop=mainEl.querySelector('#srPop');\n"
            # 1) Auto show on desktop with open right rail -> docks in right rail & schedules 9s auto-dismiss
            "window.tnSessionRecap.showItems(['完成项A','完成项B'],'sig1','w1:p1',false);\n"
            "assert.equal(pop.hidden,false);\n"
            "assert.equal(pop.dataset.dock,'rail');\n"
            "assert.equal(pop.style.left,'757px');\n"
            "assert.equal(pop.style.top,'8px');\n"
            "assert.equal(pop.style.width,'304px');\n"
            "assert.equal(pop.classList.contains('sr-expanded'),false);\n"
            "const auto1=timers.find(t=>!t.cleared&&t.ms===9000);\n"
            "assert.ok(auto1,'auto trigger schedules 9000ms dismiss');\n"
            # 1b) Resizing right rail (.rrz) via ResizeObserver updates width/left
            "railRect={left:1040,right:1440,width:400,top:0,bottom:900};\n"
            "roCb();\n"
            "assert.equal(pop.style.left,'677px');\n"
            "assert.equal(pop.style.width,'384px');\n"
            "railRect={left:1120,right:1440,width:320,top:0,bottom:900};\n"
            # 2) Hover & focusin pause auto-dismiss; mouseleave / focusout resume
            "pop.emit('mouseenter');\n"
            "assert.equal(auto1.cleared,true,'mouseenter pauses auto timer');\n"
            "pop.emit('focusin');\n"
            "pop.emit('mouseleave');\n"
            "assert.equal(timers.filter(t=>!t.cleared&&t.ms>=1500&&t.ms<=9000).length,0,'still paused while focused');\n"
            "pop.emit('focusout',{relatedTarget:null});\n"
            "const resumed=timers.filter(t=>!t.cleared&&t.ms>=1500&&t.ms<=9000).pop();\n"
            "assert.ok(resumed,'focusout resumes auto timer');\n"
            # 3) Folding right rail (body.nofr / body.spo) switches to compact; unfolding + transitionend re-docks
            "bodyEl.classList.add('nofr');\n"
            "moCb();\n"
            "assert.equal(pop.dataset.dock,'compact');\n"
            "assert.equal(pop.style.left,'375px');\n"
            "assert.equal(pop.style.top,'110px');\n"
            "assert.equal(pop.style.width,'');\n"
            "bodyEl.classList.remove('nofr');\n"
            "railRect={left:1440,right:1760,width:320,top:0,bottom:900};\n"
            "moCb();\n"
            "assert.equal(pop.dataset.dock,'compact','mid-transition stays compact');\n"
            "railRect={left:1120,right:1440,width:320,top:0,bottom:900};\n"
            "railEl.emit('transitionend');\n"
            "assert.equal(pop.dataset.dock,'rail','transitionend re-docks to rail');\n"
            "bodyEl.classList.add('spo');moCb();\n"
            "assert.equal(pop.dataset.dock,'compact','body.spo switches to compact');\n"
            "bodyEl.classList.remove('spo');\n"
            # 4) Esc yields only to visible overlays (.lb:not([hidden]), .tnp:not([hidden]), #stg:not([hidden])), NOT hidden ancestors
            "overlayNodes=[{match:'.lb:not([hidden])',closest(){return null}}];\n"
            "assert.equal(window.tnEsc({key:'Escape',target:{}}),false,'Esc yields to visible lightbox');\n"
            "assert.equal(pop.hidden,false);\n"
            "overlayNodes=[{match:'.tnp:not([hidden])',closest(){return null}}];\n"
            "assert.equal(window.tnEsc({key:'Escape',target:{}}),false,'Esc yields to visible palette');\n"
            "overlayNodes=[{match:'#stg:not([hidden])',closest(){return null}}];\n"
            "assert.equal(window.tnEsc({key:'Escape',target:{}}),false,'Esc yields to visible settings');\n"
            # Hidden ancestor (#stg[hidden] > [role=dialog]) or display:none must NOT block Esc closing #srPop
            "overlayNodes=[{match:'#stg:not([hidden])',closest(s){return s==='[hidden]'?{}:null}},{match:'.tnp:not([hidden])',_cs:{display:'none',visibility:'visible'},closest(){return null}}];\n"
            "assert.equal(window.tnEsc({key:'Escape',target:{}}),true,'Esc closes #srPop when overlays are hidden');\n"
            "assert.equal(pop.hidden,true);\n"
            "overlayNodes=[];\n"
            # Re-open auto recap to test timer auto-leave
            "window.tnSessionRecap.showItems(['完成项A','完成项B'],'sig1','w1:p1',false);\n"
            "const autoLeaveTarget=timers.filter(t=>!t.cleared&&t.ms===9000).pop();\n"
            "assert.ok(autoLeaveTarget);\n"
            # 5) Auto timer fires -> smooth leave -> hides & marks seen
            "autoLeaveTarget.cleared=true;autoLeaveTarget.fn();\n"
            "assert.equal(pop.classList.contains('sr-leaving'),true);\n"
            "const leaveT=timers.filter(t=>!t.cleared&&t.ms===220).pop();\n"
            "assert.ok(leaveT);\n"
            "leaveT.cleared=true;leaveT.fn();\n"
            "assert.equal(pop.hidden,true);\n"
            "assert.equal(ss['tn-sr-seen:w1:p1'],'sig1');\n"
            # 6) Compact bar click expands, pins, and hides progress bar
            "bodyEl.classList.add('nofr');\n"
            "window.tnSessionRecap.showItems(['完成项A','完成项B'],'sig-bar','w1:p1',false);\n"
            "assert.equal(pop.classList.contains('sr-expanded'),false);\n"
            "pop.querySelector('.sr-bar-main').emit('click');\n"
            "assert.equal(pop.classList.contains('sr-expanded'),true,'clicking compact bar expands');\n"
            "assert.equal(pop.querySelector('.sr-prog').hidden,true,'clicking compact bar hides progress');\n"
            "bodyEl.classList.remove('nofr');\n"
            # 7) main.inert（右侧格子盖满了）hides open recap without marking seen
            "mainEl.inert=true;moCb();\n"
            "assert.equal(pop.hidden,true,'covered main hides open recap');\n"
            "assert.notEqual(ss['tn-sr-seen:w1:p1'],'sig-bar');\n"
            "mainEl.inert=false;\n"
            # 8) document.hidden keeps auto-dismiss paused
            "document.hidden=true;\n"
            "const beforeHidden=timers.length;\n"
            "window.tnSessionRecap.showItems(['后台项'],'sig-hid','w1:p1',false);\n"
            "assert.equal(timers.length,beforeHidden,'hidden tab does not start countdown');\n"
            "document.hidden=false;\n"
            # 9) Manual show pins (no auto-dismiss) and expands even in compact mode
            "const beforeManual=timers.length;\n"
            "window.tnSessionRecap.showItems(['完成项A'],'sig2','w1:p1',true);\n"
            "assert.equal(pop.classList.contains('sr-expanded'),true);\n"
            "assert.equal(timers.length,beforeManual,'manual open schedules zero auto-dismiss timers');\n"
            # 10) Mobile width -> compact mode centered by CSS
            "global.innerWidth=390;wlRect={top:58,bottom:58,height:0};\n"
            "window.tnSessionRecap.pos();\n"
            "assert.equal(pop.dataset.dock,'compact');\n"
            "assert.equal(pop.style.left,'');\n"
            "assert.equal(pop.style.top,'54px');\n"
            # 11) Remount disconnects observers
            "mounts.forEach(fn=>fn());\n"
            "assert.ok(roDisc>=1&&moDisc>=1,'remount disconnects observers');\n"
            "console.log('OK');process.exit(0);\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=8)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")


class TestSessionRecapBackend(unittest.TestCase):
    def test_parse_items_handles_json_fences_and_bullets(self):
        self.assertEqual(
            llm.parse_items('```json\n["完成了附件看图", "修复了提问被直接回答", "无"]\n```'),
            ["完成了附件看图", "修复了提问被直接回答"],
        )
        self.assertEqual(
            llm.parse_items("- 调整了浮窗默认尺寸\n- 补齐了点击空白关闭"),
            ["调整了浮窗默认尺寸", "补齐了点击空白关闭"],
        )
        self.assertEqual(llm.parse_items("[]"), [])

    def test_summarize_skips_short_sessions_without_calling_llm(self):
        pane = {"id": "w1:p1", "agent": "claude"}
        with (
            mock.patch.object(llm.sess, "sessions", return_value=[("Demo", [pane])]),
            mock.patch.object(llm.sess, "transcript_path", return_value="/fake/t.jsonl"),
            mock.patch.object(llm.sess, "messages", return_value=[("me", "你", "你好", "20:00"), ("ai", "助手", "你好呀", "20:01")]),
            mock.patch.object(llm, "_call_model") as call_m,
        ):
            res = llm.summarize("w1:p1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["items"], [])
        self.assertEqual(res["skip"], "too_short")
        call_m.assert_not_called()

    def test_collect_turns_unpacks_4tuple_timestamp_and_preview_isolates_cache(self):
        pane = {"id": "w1:p9", "agent": "claude"}
        m1 = [("me", "你", "修一下", "20:01"), ("ai", "助手", "好了", "20:02"), ("ai", "助手", "已验证", "20:03")]
        m2 = [("me", "你", "修一下", "20:01"), ("ai", "助手", "好了", "20:02"), ("ai", "助手", "已验证", "20:15")]
        with (
            mock.patch.object(llm.sess, "sessions", return_value=[("Demo", [pane])]),
            mock.patch.object(llm.sess, "transcript_path", return_value="/fake/t.jsonl"),
            mock.patch.object(llm.sess, "messages", side_effect=[m1, m2]),
        ):
            _, sig1, ai1, _ = llm.collect_turns("w1:p9")
            _, sig2, ai2, _ = llm.collect_turns("w1:p9")
        self.assertEqual((ai1, ai2), (2, 2))
        self.assertNotEqual(sig1, sig2)
        with mock.patch.dict(os.environ, {"TOWER_RECAP_LOG": "/tmp/isolated-recap.log", "TOWER_RECAP_CACHE": ""}):
            self.assertEqual(llm._cache_path(), Path("/tmp/isolated-recap.cache.json"))

    def test_summarize_caches_by_signature_and_logs_without_leaking_content(self):
        pane = {"id": "w1:p2", "agent": "claude"}
        msgs = [
            ("me", "你", "帮我修个秘密 bug", "20:01"),
            ("ai", "助手", "已修复完成并测过", "20:02"),
            ("me", "你", "再把按钮改好看点", "20:03"),
            ("ai", "助手", "按钮已调整并上线", "20:04"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "recap.log"
            cache_file = Path(tmp) / "recap.cache.json"
            with (
                mock.patch.dict(os.environ, {"TOWER_RECAP_LOG": str(log_file), "TOWER_RECAP_CACHE": str(cache_file)}),
                mock.patch.object(llm.sess, "sessions", return_value=[("Demo", [pane])]),
                mock.patch.object(llm.sess, "transcript_path", return_value="/fake/t.jsonl"),
                mock.patch.object(llm.sess, "messages", return_value=msgs),
                mock.patch.object(llm, "_resolve_provider", return_value=("http://127.0.0.1:3425/v1", "ds-flash", "sk-secret")),
                mock.patch.object(llm, "_call_model", return_value='["修复秘密bug并测过", "调整按钮样式上线"]') as call_m,
            ):
                r1 = llm.summarize("w1:p2")
                r2 = llm.summarize("w1:p2")
                r3 = llm.summarize("w1:p2", force=True)
            log_txt = log_file.read_text(encoding="utf-8")

        self.assertTrue(r1["ok"] and not r1["cached"])
        self.assertEqual(r1["items"], ["修复秘密bug并测过", "调整按钮样式上线"])
        self.assertTrue(r2["ok"] and r2["cached"])
        self.assertEqual(r2["items"], r1["items"])
        self.assertTrue(r3["ok"] and not r3["cached"])
        self.assertEqual(call_m.call_count, 2)
        self.assertNotIn("sk-secret", log_txt)
        self.assertNotIn("修复秘密bug", log_txt)
        self.assertIn("step=hit", log_txt)

    def test_web_route_validates_and_returns_json(self):
        for bad in [None, {}, {"pane": ""}]:
            h = FakeHandler(bad)
            code, body, _ = web.post_run(h, "/session-recap/run", None)
            self.assertEqual(code, 400)
            self.assertFalse(body["ok"])

        h = FakeHandler({"pane": "w1:p2", "force": True})
        with mock.patch.object(web.llm, "summarize", return_value={"ok": True, "items": ["完成功能A"], "sig": "abc", "cached": False}) as fn:
            code, body, _ = web.post_run(h, "/session-recap/run", None)
        self.assertEqual(code, 200)
        self.assertEqual(body["items"], ["完成功能A"])
        fn.assert_called_once_with("w1:p2", force=True)


if __name__ == "__main__":
    unittest.main()
