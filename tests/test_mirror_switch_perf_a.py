"""方案 A 回归测试：打字零重排（mirror_nav + grow）、part=main 去重（X-Part-NoMsgs）、feed 并行。"""
import json
import shutil
import subprocess
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from unittest import mock

from tests import test_mirror_server as T
import tower_app.features.web.chat.mirror_sessions as ms
import tower_plugins.machine.ui as machine_ui
import tower_app.features.web.chat.mirror_ui_chat as chat_ui
from tower_plugins.parking import mirror_park_state as park_state  # noqa: E402


@unittest.skipUnless(shutil.which("node"), "需要 node 执行前端脚本")
class TestTypingZeroReflow(unittest.TestCase):
    def test_perf_observer_ignores_textarea_and_chat_mutations_and_coalesces_raf(self):
        script = machine_ui.JS.replace("<script>", "").replace("</script>", "")
        harness = r'''
var posCalls=0,rafQueue=[],listeners={},moCb=null;
function mkEl(tag,id){return {tagName:tag,id:id||'',dataset:{},style:{setProperty(){},removeProperty(){}},
  classList:{_s:new Set(),contains(k){return this._s.has(k)},toggle(k,v){v?this._s.add(k):this._s.delete(k)}},
  contains(x){return x===this||(this._children||[]).some(c=>c===x||c.contains&&c.contains(x))},
  querySelector:()=>({setAttribute(){},textContent:'',replaceChildren(){}}),
  getBoundingClientRect:()=>{posCalls++;return {left:0,right:800,top:0,bottom:600,width:800,height:600}},
  getClientRects:()=>[{width:800,height:44}]};}
var perfEl=mkEl('DETAILS','tn-perf');
var chatEl=mkEl('DIV','chat');
var bubbleEl=mkEl('DIV','b1');chatEl._children=[bubbleEl];
var txtEl=mkEl('TEXTAREA','txt');
var railEl=mkEl('ASIDE','rail');
var sayEl=mkEl('FORM','say');
var body=mkEl('BODY','');perfEl.parentNode=body;
var document={readyState:'complete',body:body,hidden:true,
  documentElement:{clientWidth:1280},
  getElementById:id=>id==='chat'?chatEl:null,
  querySelectorAll:s=>s==='#tn-perf'?[perfEl]:[],
  querySelector:s=>s==='#tn-perf'?perfEl:s==='#rail'?railEl:s==='.say'?sayEl:null,
  addEventListener(k,f){(listeners[k]??=[]).push(f)}};
var window={addEventListener(k,f){(listeners['w:'+k]??=[]).push(f)}};
global.document=document;global.window=window;global.innerHeight=900;
global.matchMedia=()=>({matches:false});
global.getComputedStyle=()=>({display:'block',visibility:'visible'});
global.requestAnimationFrame=fn=>{rafQueue.push(fn);return rafQueue.length};
global.ResizeObserver=function(cb){this.observe=()=>{};this.disconnect=()=>{}};
global.MutationObserver=function(cb){moCb=cb;this.observe=()=>{}};
global.fetch=()=>new Promise(()=>{});
''' + script + r'''
var afterInit=posCalls;
// 1. document 没有挂 input 监听
var hasInput=!!(listeners['input']&&listeners['input'].length);
// 2. textarea 和 #chat 内部变更不触发 position
moCb([{target:txtEl},{target:chatEl},{target:bubbleEl}]);
var rafAfterIgnored=rafQueue.length;
// 3. 多次 #rail 变更在同一帧内合并成一次 rAF
moCb([{target:railEl}]);moCb([{target:railEl}]);moCb([{target:body}]);
var rafAfterBurst=rafQueue.length;
while(rafQueue.length)rafQueue.shift()();
var afterFlush=posCalls;
console.log(JSON.stringify({hasInput,rafAfterIgnored,rafAfterBurst,delta:afterFlush-afterInit}));
'''
        r = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertFalse(got["hasInput"])
        self.assertEqual(got["rafAfterIgnored"], 0)
        self.assertEqual(got["rafAfterBurst"], 1)
        self.assertEqual(got["delta"], 1)

    def test_grow_skips_style_writes_on_single_line_typing(self):
        idx = chat_ui.EXT_JS.index("var growH=0,growBase=0;")
        grow_src = chat_ui.EXT_JS[idx:chat_ui.EXT_JS.index("function cxUnknown", idx)]
        harness = r'''
var writes=0,moves=0,sh=46,ch=46;
var c={scrollHeight:2000,clientHeight:500,_t:1500,get scrollTop(){return c._t},set scrollTop(v){moves++;c._t=v}};
var t={value:'a',_h:'',get scrollHeight(){return sh},get clientHeight(){return ch},
  style:{get height(){return t._h},set height(v){writes++;t._h=v}}};
function ready(){}
''' + grow_src + r'''
grow();grow();grow();
var wSingle=writes,mSingle=moves;
sh=92;grow();
var wMulti=writes,hMulti=t._h;
sh=46;grow();
var hShrink=t._h,wAfterShrink=writes;
grow();grow();
var wAfterBackToSingle=writes-wAfterShrink;
console.log(JSON.stringify({wSingle,mSingle,wMulti,hMulti,hShrink,wAfterBackToSingle}));
'''
        r = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["wSingle"], 0)
        self.assertEqual(got["mSingle"], 0, "单行打字不改对话位置")
        self.assertEqual(got["wMulti"], 1)
        self.assertEqual(got["hMulti"], "92px")
        self.assertEqual(got["hShrink"], "")
        self.assertEqual(got["wAfterBackToSingle"], 0)

    def test_branch_hook_ignores_missing_msgs_when_rewind_active(self):
        import tower_app.features.web.chat.mirror_ui_branch as branch_ui
        harness = r'''
var hooks=[],mounts=[],P="w1:p1",FEED="/s/w1%3Ap1/m",c=null;
var store={"mirror-rewind:w1:p1:/s/w1%3Ap1/m":JSON.stringify({cut:"m1",ids:["m1"],users:["m1"],done:false})};
global.sessionStorage={getItem:k=>store[k]||null,setItem:(k,v)=>{store[k]=v},removeItem:k=>{delete store[k]}};
''' + branch_ui.BRANCH_JS + r'''
hooks.forEach(fn=>fn({tok:"t1"}));
console.log("OK");
'''
        r = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "OK")


class TestPartNoMsgsHeader(T.TestSessionsPage):
    def test_x_part_nomsgs_omits_msgs_but_keeps_main_and_receipts(self):
        code, body, _ = self.req("GET", "/s/w1%3Ap1?part=main", **{"X-Part-NoMsgs": "1"})
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertNotIn("msgs", data)
        self.assertIn('id="chat"', data["main"])
        self.assertIn("send_receipts", data)


class TestPartFastStatus(unittest.TestCase):
    def test_part_feed_uses_status_fast_without_terminal_read(self):
        from contextlib import ExitStack
        pane = {"id": "w1:p1", "name": "甲", "status": "做完", "color": "#2f6fdb", "sid": "s1", "agent": "claude"}
        groups = [("Tower", [pane])]
        patches = [
            mock.patch.object(ms, "sessions", return_value=groups),
            mock.patch.object(ms.mc, "warm", lambda *a, **k: None),
            mock.patch.object(ms.mirror_wait, "token", return_value="tok1"),
            mock.patch.object(ms.mirror_wait, "statuses", return_value="st"),
            mock.patch.object(ms, "_msgs", return_value=("p.jsonl", [("m1", "<div>hi</div>")], {})),
            mock.patch.object(ms, "_enrich", lambda g: None),
            mock.patch.object(ms, "_activity", return_value=None),
            mock.patch.object(ms.appr, "card", return_value=None),
            mock.patch.object(ms, "_line", return_value=None),
            mock.patch.object(ms.mirror_status_fill.mirror_status_line, "status_line",
                              side_effect=AssertionError("part=main 不应同步读屏")),
            mock.patch.object(ms.mirror_status_fill, "fill", return_value={"model": "Opus", "source": "record"}),
            mock.patch.object(ms.pending, "tick", return_value=None),
            mock.patch.object(ms.mirror_background, "state", return_value=None),
            mock.patch.object(ms.mirror_background, "footer", return_value=""),
            mock.patch.object(ms.mirror_list, "side", return_value="<side/>"),
            mock.patch.object(ms.mirror_pins, "load", return_value=[]),
            mock.patch.object(ms, "_waitlist", return_value={"waitlist": []}),
            mock.patch.object(ms, "_subs", return_value=None),
            mock.patch.object(ms.mirror_ctx, "card", return_value={"pct": 10}),
            mock.patch.object(ms, "_git", return_value=None),
            mock.patch.object(ms.plugins, "ask", return_value=None),
            mock.patch.object(_docs_panel, "render", return_value=("", False, False, "", [])),
            mock.patch.object(ms.plugins, "ask", return_value=""),
            mock.patch.object(ms.mirror_codex, "render", return_value=""),
            mock.patch.object(park_state, "park_state", return_value={"eligible": True}),
            mock.patch.object(ms, "_session_git", return_value=None),
        ]
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            d = ms.feed("w1:p1", part="tok")
            stack.enter_context(mock.patch.dict(ms._GIT_LAST, clear=True))
            ms._git_keep(pane, {"branch": "main"})
            again = ms.feed("w1:p1", part="tok")
            other = dict(pane, sid="s2")
            groups[0][1][0] = other
            swapped = ms.feed("w1:p1", part="tok")
            ms._git.assert_not_called()  # 首包只带上一轮算好的，不现算
        self.assertEqual(d["status_line"], {"model": "Opus", "source": "record"})
        self.assertEqual([d["git"], again["git"], swapped["git"]], [None, {"branch": "main"}, None])

    def test_status_fast_opencode_and_non_dict(self):
        import tower_app.features.web.chat.mirror_status_fill as sf
        with mock.patch("tower_plugins.ai_opencode.tool.status", return_value={"runtime": "opencode", "model": "m"}) as oc:
            self.assertEqual(sf.status_fast({"agent": "opencode", "id": "w1:p1"}, None), {"runtime": "opencode", "model": "m"})
            oc.assert_called_once()
        self.assertEqual(sf.status_fast(None, None)["source"], "unknown")


class TestSchemeA2InstantSwitch(unittest.TestCase):
    def test_sessions_stale_ok_returns_immediately_and_refreshes_in_background(self):
        import time as _t
        calls = []

        def fake_sessions():
            calls.append(1)
            return [("Tower", [{"id": "w1:p1", "name": f"v{len(calls)}"}])]

        clock = [100.0]
        with mock.patch.object(ms, "_SESSION_CACHE", None), \
                mock.patch.object(ms, "_SESSION_REFRESHING", False), \
                mock.patch.object(ms, "_sessions", side_effect=fake_sessions), \
                mock.patch.object(ms, "_overlay_titles", lambda g: None), \
                mock.patch.object(ms.time, "monotonic", side_effect=lambda: clock[0]):
            first = ms.sessions(stale_ok=True)
            self.assertEqual(first[0][1][0]["name"], "v1")
            clock[0] = 105.0
            # 过期后 stale_ok=True 立刻回旧快照，不阻塞，并在后台刷新
            stale = ms.sessions(stale_ok=True)
            self.assertEqual(stale[0][1][0]["name"], "v1")
            deadline = _t.monotonic() + 2.0
            while ms._SESSION_REFRESHING and _t.monotonic() < deadline:
                _t.sleep(0.01)
            self.assertFalse(ms._SESSION_REFRESHING, "后台刷新线程应在 2s 内完成并复位")
            self.assertEqual(len(calls), 2)
            refreshed = ms.sessions(stale_ok=True)
            self.assertEqual(refreshed[0][1][0]["name"], "v2")

    @unittest.skipUnless(shutil.which("node"), "需要 node 执行前端脚本")
    def test_go_does_not_wait_for_slow_diff_before_mounting(self):
        from tests.test_mirror_ui_warm import SETUP
        from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS
        from tower_plugins.parking import hooks as park_hooks
        code = SETUP + r'''
var mounted=0,main={innerHTML:'old',dataset:{pid:P},classList:{add(){},remove(){},toggle(){}}};
$=id=>id==='main'?main:null;
document.body.classList.toggle=()=>{};
fetch=function(u){calls.push(u);
  if(u.endsWith('/diff'))return new Promise(()=>{});  // /diff 永不返回
  return Promise.resolve({ok:true,json:()=>Promise.resolve({pid:'w1:p1',main:'<div>ok</div>',nav:'',sw:'',bodyclass:'',tok:'t1'})})};
function DOMParser(){}
DOMParser.prototype.parseFromString=()=>({getElementById:()=>({innerHTML:'ok',dataset:{pid:'w1:p1'}}),querySelector:()=>null,body:{classList:{contains:()=>false}}});
mount=function(){mounted++};
''' + CTL_JS + r'''
(async()=>{go('/s/w1:p1',true,null);await flush();await flush();
console.log(JSON.stringify({mounted,calls,main:main.innerHTML}))})()
'''
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["mounted"], 1)
        self.assertEqual(got["main"], "ok")
        self.assertIn("/s/w1:p1/diff", got["calls"])

    def test_park_eligible_cached_and_bypassed_on_fresh(self):
        import tempfile
        from pathlib import Path
        import tower_plugins.parking.mirror_park_state as ps
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as tf:
            tf.write("{}\n")
            tpath = tf.name
        self.addCleanup(lambda: Path(tpath).unlink(missing_ok=True))
        pane = {"id": "w1:p1", "sid": "s1", "agent": "claude", "cwd": "/tmp", "status": "做完"}
        rec = {"pane": "w1:p1", "session": "s1", "transcript": tpath, "identity_error": "", "parent_reason": ""}
        with mock.patch.object(ps, "_ELIGIBLE_CACHE", {}), \
                mock.patch.object(ps.park_service, "eligible", return_value={"pane": "w1:p1", "eligible": True, "status": "idle", "reason": ""}) as el:
            ps._eligible_cached(pane, rec, fresh=False)
            ps._eligible_cached(pane, rec, fresh=False)
            self.assertEqual(el.call_count, 1)
            ps._eligible_cached(pane, rec, fresh=True)
            self.assertEqual(el.call_count, 2)


class TestSchemeBAsyncPeripherals(unittest.TestCase):
    def test_part_feed_skips_heavy_peripherals_and_uses_sentinel_tok(self):
        from contextlib import ExitStack
        pane = {"id": "w1:p1", "name": "甲", "status": "做完", "color": "#2f6fdb", "sid": "s1", "agent": "claude"}
        groups = [("Tower", [pane])]
        patches = [
            mock.patch.object(ms, "sessions", return_value=groups),
            mock.patch.object(ms.mc, "warm", lambda *a, **k: None),
            mock.patch.object(ms, "_msgs", return_value=("p.jsonl", [("m1", "<div>hi</div>")], {})),
            mock.patch.object(ms, "_enrich", lambda g: None),
            mock.patch.object(ms, "_activity", return_value=None),
            mock.patch.object(ms.appr, "card", return_value=None),
            mock.patch.object(ms, "_line", return_value=None),
            mock.patch.object(ms.mirror_status_fill, "status_fast", return_value={"model": "Opus", "source": "record"}),
            mock.patch.object(ms.pending, "tick", return_value=None),
            mock.patch.object(ms.mirror_background, "state", return_value=None),
            mock.patch.object(ms.mirror_background, "footer", return_value=""),
            mock.patch.object(ms.mirror_list, "side", side_effect=AssertionError("part=main 不应同步算左栏")),
            mock.patch.object(ms.mirror_ctx, "card", side_effect=AssertionError("part=main 不应同步算圆环")),
            mock.patch.object(ms, "_git", side_effect=AssertionError("part=main 不应同步跑 git")),
            mock.patch.object(park_state, "park_state", side_effect=AssertionError("part=main 不应同步算停放")),
            mock.patch.object(ms, "_waitlist", return_value={"waitlist": []}),
            mock.patch.object(ms, "_subs", return_value=None),
            mock.patch.object(ms.plugins, "ask", return_value=None),
            mock.patch.object(_docs_panel, "render", return_value=("", False, False, "", [])),
            mock.patch.object(ms.plugins, "ask", return_value=""),
            mock.patch.object(ms.mirror_codex, "render", return_value=""),
        ]
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            d = ms.feed("w1:p1", part="tok")
        self.assertEqual(d["tok"], "part")
        self.assertIsNone(d["side"])
        self.assertIsNone(d["ring"])
        self.assertIsNone(d["git"])
        self.assertEqual(d["park"]["status"], "loading")
        self.assertFalse(d["park"]["eligible"])

    @unittest.skipUnless(shutil.which("node"), "需要 node 执行前端脚本")
    def test_park_hook_inserts_dialog_in_acts_and_updates_on_need_hub_flip(self):
        from tests.test_mirror_ui_warm import SETUP
        from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS
        from tower_plugins.parking import hooks as park_hooks
        code = SETUP + r'''
P="w1:p1";var f=null;
var btn={disabled:true,title:"",attrs:{"data-pk-pane":"w1:p1"},parentNode:{attrs:{},setAttribute(k,v){this.attrs[k]=v},removeAttribute(k){delete this.attrs[k]}},
  getAttribute(k){return this.attrs[k]},setAttribute(k,v){this.attrs[k]=v}};
var box=null,inserted=[];
var acts={insertAdjacentHTML(pos,h){inserted.push(h);box={hidden:true,hasHub:h.indexOf('name="pk-hub"')>=0,
  querySelector(s){return this.hasHub&&s.indexOf("pk-hub")>=0?{}:null},remove(){box=null}}}};
$=id=>id==="parkbtn"?btn:id==="pk-confirm"?box:null;
document.querySelector=s=>s===".head .acts"?acts:null;
''' + CTL_JS + park_hooks.CHAT_JS + r'''
var run=d=>hooks.forEach(fn=>fn(d));
run({park:{eligible:true,need_hub:false},park_dialog:'<div id="pk-confirm">no-hub</div>'});
var firstOk=!btn.disabled&&box&&!box.hasHub&&inserted.length===1;
run({park:{eligible:true,need_hub:true},park_dialog:'<div id="pk-confirm"><input name="pk-hub"></div>'});
var flipped=box&&box.hasHub&&inserted.length===2;
console.log(JSON.stringify({firstOk,flipped}));
'''
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertTrue(got["firstOk"])
        self.assertTrue(got["flipped"])


if __name__ == "__main__":
    unittest.main()
