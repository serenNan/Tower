"""执行真实挂载 scroll 回调，旧 chat 的晚到事件不得作用于列表或新 chat。"""
import json
import re
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms
import tower_app.features.web.chat.mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_order import ORDER_JS


@unittest.skipUnless(shutil.which("node"), "需要 node 执行 scroll 回调")
class TestMountedScroll(unittest.TestCase):
    def run_js(self, target):
        binding = ui.JS.split("if(c){stick=true;", 1)[1].split('c.addEventListener("load"', 1)[0]
        setup = "var calls={sync:0,older:0},handler,stick=false;var old={scrollTop:0,addEventListener(k,f){handler=f}},c=old;"
        setup += "function gap(){return 10};function sync(){calls.sync++};function older(){calls.older++};var glide=0,chatTap=true;"
        code = setup + binding + f"c={target};handler.call(old);console.log(JSON.stringify(calls));"
        result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_old_scroll_after_list_unmount_is_ignored(self):
        self.assertEqual(self.run_js("null"), {"sync": 0, "older": 0})

    def test_old_scroll_does_not_operate_on_new_chat(self):
        self.assertEqual(self.run_js("{scrollTop:0}"), {"sync": 0, "older": 0})

    def scroll(self, tops, height=300):
        """从底部滚过这几个位置，数触发了几次取旧页。"""
        binding = ui.JS.split("if(c){stick=true;", 1)[1].split('c.addEventListener("load"', 1)[0]
        code = ("var n=0,handler,stick,glide=0,chatTap=true,gap=()=>5,sync=()=>{},older=()=>n++;var c={clientHeight:%d,scrollTop:5000,"
                "addEventListener(k,f){handler=f}};" % height + binding
                + "for(const top of %s){c.scrollTop=top;handler.call(c)}console.log(JSON.stringify([n,chatTap]));if(Date.now()-glide>5000)process.exit(1)" % json.dumps(tops))
        result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_older_is_fetched_five_screens_early_only_when_going_up(self):
        self.assertEqual(self.scroll([4000, 1600]), [0, False])  # 离顶还有五屏多；滚动过就解除「点开过」
        self.assertEqual(self.scroll([1490]), [1, False])
        self.assertEqual(self.scroll([1490, 1491, 1499]), [1, False])  # 往下滚不取

    def test_only_scrolling_up_leaves_the_bottom(self):
        binding = ui.JS.split("if(c){stick=true;", 1)[1].split('c.addEventListener("load"', 1)[0]
        code = ("var handler,stick=true,glide=0,chatTap=false,far=0,gap=()=>far,sync=()=>{},older=()=>{};"
                "var c={clientHeight:300,scrollTop:5000,addEventListener(k,f){handler=f}};" + binding + """
const go=(top,left)=>{c.scrollTop=top;far=left;handler.call(c);return stick},out=[];
out.push(go(5000,190));               // 右栏滑出来把底顶下去，滚动事件正好这时到
out.push(go(4990,200),go(4995,195));  // 真往上翻；再往下一点还没到底
out.push(go(5190,0));                 // 回到底
chatTap=true;out.push(go(5200,600));  // 点开长内容后往下看，不能算贴底
console.log(JSON.stringify(out))""")
        result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [True, False, False, True, False])

    def test_rows_added_by_plugins_do_not_push_the_view_when_older_messages_arrive(self):
        """往上翻接旧消息：插件给每条气泡补的一行（书签）要先补好再对位置，否则眼前内容被顶下去，看着一抽一抽。"""
        deco = "function deco(root){" + ui.JS.split("function deco(root){", 1)[1].split("\nfunction copy(", 1)[0]
        prepend = "function prepend(msgs){" + ui.JS.split("function prepend(msgs){", 1)[1].split("\nfunction older()", 1)[0]
        code = """
var window=globalThis,rows=[],top0=100,noop=()=>{},turns=noop,foldToolTurns=noop,awRefresh=noop,fullDecorate=noop,tblDecorate=noop,restore=noop;
var mine={isConnected:true,getBoundingClientRect:()=>({height:50,bottom:c.scrollHeight-c.scrollTop-900})};
var c={scrollTop:top0,querySelector:()=>null,querySelectorAll:()=>[],insertAdjacentHTML(w,h){h.split('|').filter(Boolean).forEach(()=>rows.push(100))},
 get scrollHeight(){return 1000+rows.reduce((a,b)=>a+b,0)}};
function viewAnchor(){return {node:mine}}
var book=()=>{rows=rows.map(h=>h===100?140:h)};window.tnRowDeco=[()=>{throw Error('坏插件不拖累别人')},book];console.error=noop;
function qrail(){book()}
""" + deco + "\n" + prepend + """
var before=mine.getBoundingClientRect().bottom;prepend([{id:1,html:'a|'},{id:2,html:'b|'}]);
console.log(JSON.stringify([rows,mine.getBoundingClientRect().bottom-before]))"""
        result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [[140, 140], 0])

    def test_chat_events_feed_the_guards(self):
        binding = ui.JS.split('c.addEventListener("load"', 1)[1].split("c.addEventListener(\"click\",function(e){var t=", 1)[0]
        code = ("var on={},chatTap=false,seen=[],FIT={observe:x=>seen.push(x)},$=()=>'card',touchOn=()=>{};"
                "var byTouch=true;var c={addEventListener(k,f,o){on[k]=[f,o]}};c.addEventListener(\"load\"" + binding + """
const tap=hit=>{chatTap=false;on.click[0]({target:{closest:s=>s.split(',').includes(hit)}});return chatTap};
console.log(JSON.stringify([tap(''),tap('a'),tap('.awbtn-row'),on.click[1],on.touchstart[0]===touchOn,seen.length,(on.wheel[0](),byTouch)]))""")
        result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [True, False, False, True, True, 2, False])

    def test_mount_drops_pending_page_and_touch(self):
        head = ui.JS.split("function mount(){", 1)[1].split("if(c){stick=true;", 1)[0]
        self.assertIn("TOUCH=false;byTouch=false;chatTap=false;glide=0;olderDue=null;clearTimeout(dueT);if(FIT)FIT.disconnect();", head)

    def test_current_chat_scroll_still_syncs_and_loads_older(self):
        self.assertEqual(self.run_js("old"), {"sync": 1, "older": 1})


OLDER_JS = ui.JS[ui.JS.index("var TOUCH=false"):ui.JS.index("function loadUntil(")] + ORDER_JS[ORDER_JS.index("function viewAnchor("):ORDER_JS.index("function keepAnchor(")]
PAGE = r"""
var now=1000,timers=[],calls=[],P='p',HGEN=1,FEED='/m',loading=false,moreOld=true,reply={msgs:[{id:'old',html:'<b>'}],more:true},stick=true,downs=0,resized;
const window={ResizeObserver:function(f){resized=f}},ResizeObserver=window.ResizeObserver;
const gap=()=>c.scrollHeight-c.scrollTop-300,sync=()=>{},down=()=>{downs++;c.scrollTop=c.scrollHeight-300};
Date.now=()=>now;
const setTimeout=(f,ms)=>{timers.push({f,at:now+ms});return timers.length},clearTimeout=id=>{if(timers[id-1])timers[id-1].f=null};
function pass(ms){now+=ms;for(const t of timers)if(t.f&&t.at<=now){const f=t.f;t.f=null;f()}}
const restore=()=>{},deco=()=>{},historyError=(a,text)=>calls.push(text);
const fetch=()=>Promise.resolve({ok:true,json:()=>reply}),flush=()=>new Promise(r=>setImmediate(r));
var c={scrollTop:40,scrollHeight:1000,contains:n=>!!n.inChat,querySelector:s=>s==='[data-id]'?{dataset:{id:'first'}}:null,
  insertAdjacentHTML(){calls.push('insert');this.scrollHeight+=700;this.scrollTop+=anchored}};
var anchored=0;  // 浏览器自己先补的那一段
function finger(){const on={};const n={addEventListener:(k,f)=>on[k]=f,removeEventListener:k=>delete on[k]};
  touchOn({target:n});return {up:(rest=[])=>on.touchend({touches:rest}),on}}
const assert=require('node:assert/strict');
"""


@unittest.skipUnless(shutil.which("node"), "需要 node 执行翻页脚本")
class TestOlderWaitsForFinger(unittest.TestCase):
    """手机往上翻：手指按着、还在惯性滑的时候不插旧消息，停稳才插，眼前内容离底的距离不变。"""

    def run_js(self, body):
        code = PAGE + OLDER_JS + "(async()=>{" + body + "})().catch(e=>{console.error(e);process.exit(1)})"
        result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mouse_inserts_at_once_and_keeps_place(self):
        self.run_js("older();await flush();assert.deepEqual(calls,['insert']);assert.equal(c.scrollTop,740);assert(!loading)")

    def test_wheel_or_trackpad_does_not_wait_for_the_page_to_rest(self):
        self.run_js("glide=now;older();await flush();assert.deepEqual(calls,['insert'],'滚轮还在滚也马上接，不让人撞顶干等')")

    def test_wheel_after_touch_stops_waiting(self):
        self.run_js("finger().up();byTouch=false;glide=now;older();await flush();assert.deepEqual(calls,['insert'])")

    def test_keeps_the_line_in_view_even_if_height_changes_below(self):
        self.run_js("""let y=90;const row={isConnected:true,getBoundingClientRect:()=>({top:y-(c.scrollTop-40),bottom:y+50-(c.scrollTop-40),height:50})};
c.getBoundingClientRect=()=>({top:80});c.querySelectorAll=()=>[row];
c.insertAdjacentHTML=function(){this.scrollHeight+=730;y+=700};
older();await flush();assert.equal(c.scrollTop,740);assert.equal(row.getBoundingClientRect().top,90)""")

    def test_line_below_stays_when_the_anchor_loses_its_head(self):
        self.run_js("""let y=90,h=82;const row={isConnected:true,getBoundingClientRect:()=>({top:y-(c.scrollTop-40),bottom:y+h-(c.scrollTop-40),height:h})};
c.getBoundingClientRect=()=>({top:80});c.querySelectorAll=()=>[row];
c.insertAdjacentHTML=function(){this.scrollHeight+=668;y+=700;h=50};
older();await flush();assert.equal(row.getBoundingClientRect().bottom,172,'「执行过程」挪到新首行，下面的字不动')""")

    def test_edit_pencil_is_installed_before_the_place_is_restored(self):
        deco = ui.JS.split("function deco(root){", 1)[1].split("function copy(", 1)[0]
        self.assertIn("window.tnEditDeco(root)", deco)
        self.assertLess(ui.JS.index("deco(c);\nvar r=a"), ui.JS.index("c.scrollTop=r&&r.height"))

    def test_hidden_anchor_falls_back_to_height(self):
        self.run_js("""let gone=false;const row={isConnected:true,getBoundingClientRect:()=>gone?{top:0,bottom:0,height:0}:{top:90,bottom:140,height:50}};
c.getBoundingClientRect=()=>({top:80});c.querySelectorAll=()=>[row];const add=c.insertAdjacentHTML;
c.insertAdjacentHTML=function(){add.call(this);gone=true};older();await flush();assert.equal(c.scrollTop,740)""")

    def test_finger_down_holds_until_still(self):
        self.run_js("""const f=finger();older();await flush();pass(5000);assert.deepEqual(calls,[]);assert(loading);
f.up();pass(100);glide=now;pass(60);assert.deepEqual(calls,[],'惯性滑动中');pass(100);
assert.deepEqual(calls,['insert']);assert.equal(c.scrollTop,740);assert(!loading)""")

    def test_page_arriving_mid_glide_waits(self):
        self.run_js("""finger().up();older();await flush();pass(100);assert.deepEqual(calls,[]);pass(60);assert.deepEqual(calls,['insert'])""")

    def test_second_finger_still_down(self):
        self.run_js("""const f=finger();older();await flush();f.up([{target:{inChat:true}}]);pass(1000);assert.deepEqual(calls,[]);
f.up();pass(200);assert.deepEqual(calls,['insert'])""")

    def test_finger_resting_elsewhere_does_not_block(self):
        self.run_js("""const f=finger();older();await flush();f.up([{target:{}}]);pass(200);assert.deepEqual(calls,['insert'])""")

    def test_browser_that_anchors_by_itself_is_not_corrected_twice(self):
        self.run_js("anchored=700;older();await flush();assert.equal(c.scrollTop,740)")

    def test_jump_does_not_wait_behind_a_held_page(self):
        self.run_js("""finger();older();await flush();assert(loading);olderNow();assert.deepEqual(calls,['insert']);assert(!loading)""")
        self.assertRegex(ui.JS, r"function loadUntil\(tid,done\)\{[^\n]*\nolderNow\(\);")

    def test_switched_session_drops_the_page(self):
        self.run_js("""const f=finger();older();await flush();HGEN++;f.up();pass(500);assert.deepEqual(calls,[])""")

    def test_growth_below_while_loading_does_not_shift(self):
        self.run_js("""const f=finger();older();c.scrollHeight+=300;await flush();f.up();pass(200);assert.equal(c.scrollTop,740)""")

    def test_layout_change_keeps_reader_at_bottom(self):
        self.run_js("""c.scrollTop=506;resized();assert.equal(gap(),0,'右栏滑出来后补到底');resized();assert.equal(downs,1,'已经到底就不再写');
c.scrollHeight+=200;stick=false;resized();assert.equal(downs,1,'正在翻历史不拽回去');
stick=true;const f=finger();resized();assert.equal(downs,1,'手指按着不抢');f.up();
chatTap=true;resized();now+=9000;resized();assert.equal(downs,1,'点开过内容，过多久都不拽');chatTap=false;resized();assert.equal(downs,2)""")

    def test_state_names_do_not_clash_with_other_scripts(self):
        for name in ("TOUCH", "byTouch", "glide", "olderDue", "dueT", "FIT", "chatTap"):
            self.assertEqual(len(re.findall(r"(?:var |,)%s=(?!=)" % name, ui.JS)), 1, name)
        for name in ("olderSoon", "olderNow", "touchOn", "prepend"):
            self.assertEqual(ui.JS.count("function %s(" % name), 1, name)
