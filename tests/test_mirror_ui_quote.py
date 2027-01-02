"""选字引用：委托选区、追加草稿、失效保护与窄屏定位。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui

QUOTE_JS = getattr(ui, "QUOTE_JS", "")
QUOTE_CSS = getattr(ui, "QUOTE_CSS", "")
NODE = shutil.which("node")
SETUP = r'''
var mounts=[],hooks=[],P="one",inputs=0,focused=0,cleared=0,created=[],timers=new Map(),serial=0;
function el(){return {nodeType:1,isConnected:true,hidden:false,style:{},listeners:{},
 addEventListener:function(k,f){(this.listeners[k]||(this.listeners[k]=[])).push(f)},
 appendChild:function(x){created.push(x)},contains:function(x){return x===this||x.owner===this},
 closest:function(){return this.owner||null},setAttribute:function(){},
 getBoundingClientRect:()=>({width:88,height:44}),offsetWidth:88,offsetHeight:44,
 dispatchEvent:function(e){(this.listeners[e.type]||[]).forEach(f=>f(e))}}}
var document=el(),window=el(),body=el();document.body=body;window.innerWidth=390;window.innerHeight=844;
var c=el(),t=el(),f=el(),inside=el(),second=el(),outside=el();inside.owner=inside;second.owner=second;
c.getBoundingClientRect=null;c.contains=x=>x===inside||x===second;inside.contains=x=>x===inside||x.owner===inside;
inside.closest=s=>s===".b.ai .in"?inside:null;second.closest=s=>s===".b.ai .in"?second:null;
outside.closest=()=>null;t.value="";t.disabled=false;t.readOnly=false;
t.focus=()=>focused++;t.setSelectionRange=(a,b)=>{t.selectionStart=a;t.selectionEnd=b};
t.addEventListener("input",()=>inputs++);
var opened=[],added=[];function pdOpen(o){opened.push(o)}function pdAddQuote(q,v){added.push([q,v])}
var selection=null,rect={left:100,top:100,right:160,bottom:120,width:60,height:20};
window.getSelection=()=>selection;
function getSelection(){return selection}
function Event(type,opts){this.type=type;this.bubbles=opts&&opts.bubbles}
function setTimeout(fn){var n=++serial;timers.set(n,fn);return n}
function clearTimeout(n){timers.delete(n)}
function flush(){var jobs=[...timers.values()];timers.clear();jobs.forEach(fn=>fn())}
document.createElement=()=>el();
function select(text="选中文字",a=inside,b=a,ancestor=a,settle=true){
 var start={nodeType:3,parentElement:a,owner:a},end={nodeType:3,parentElement:b,owner:b};
 selection={rangeCount:1,isCollapsed:false,toString:()=>text,
 getRangeAt:()=>({startContainer:start,endContainer:end,commonAncestorContainer:ancestor,
 getBoundingClientRect:()=>rect,getClientRects:()=>[rect]}),
 removeAllRanges:()=>{cleared++;selection=null}};
 fire(document,"selectionchange");if(settle)flush();return button()}
function fire(host,type,extra={}){var e=Object.assign({type,defaultPrevented:false,
 preventDefault(){this.defaultPrevented=true}},extra);host.dispatchEvent(e);return e.defaultPrevented}
function button(){return created.find(x=>x.className==="tnquote")}
function visible(){var b=button();return !!b&&!b.hidden&&b.style.display!=="none"}
function click(){var b=button();if(b)fire(b,"click")}
function state(){return {value:t.value,inputs,focused,cleared,visible:visible(),opened:opened.map(o=>o.quote)}}
'''


class QuoteWiringTest(unittest.TestCase):
    def test_wired_once_in_shared_closure(self):
        self.assertTrue(QUOTE_JS, "引用脚本尚未接入会话页")
        self.assertEqual(ui.JS.count(QUOTE_JS), 1)
        self.assertIn(QUOTE_CSS, ui.CSS)
        self.assertIn(".tnquote", QUOTE_CSS)
        self.assertIn('"selectionchange"', QUOTE_JS)
        self.assertNotIn("fetch(", QUOTE_JS)
        self.assertNotIn("requestSubmit", QUOTE_JS)


@unittest.skipUnless(NODE, "需要 node 执行选区交互")
class QuoteBehaviorTest(unittest.TestCase):
    def run_js(self, action):
        source = SETUP + QUOTE_JS + '\nmounts.forEach(fn=>fn());\n' + action
        result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_empty_external_and_cross_bubble_selections_hide_button(self):
        got = self.run_js('''var out=[];
[()=>{selection=null;fire(document,"selectionchange");flush()},()=>select("  "),
 ()=>select("外部",outside),()=>select("跨气泡",inside,second,c),
 ()=>{select();selection.isCollapsed=true;fire(document,"selectionchange");flush()},
 ()=>{select();selection.rangeCount=0;fire(document,"selectionchange");flush()}]
.forEach(fn=>{fn();out.push(visible())});console.log(JSON.stringify(out));''')
        self.assertEqual(got, [False] * 6)

    def test_selection_must_belong_to_current_chat_and_one_range(self):
        got = self.run_js('''select();selection.rangeCount=2;fire(document,"selectionchange");flush();
var a=visible();c.contains=()=>false;select();console.log(JSON.stringify([a,visible()]));''')
        self.assertEqual(got, [False, False])

    def test_click_opens_float_input_with_selected_text_and_leaves_main_input_alone(self):
        got = self.run_js(r'select(" 第一行\n\n  代码缩进\n末行 ");click();var o=opened[0];console.log(JSON.stringify([state(),o.anchor,o.value,!!o.must]));')
        self.assertEqual(got[0], {"value": "", "inputs": 0, "focused": 0, "cleared": 1, "visible": False,
                                  "opened": ["第一行\n\n  代码缩进\n末行"]})
        self.assertEqual(got[1], {"left": 100, "top": 100, "right": 160, "bottom": 120})
        self.assertEqual(got[2:], ["", False])

    def test_confirming_float_input_adds_quote_with_reply_and_blank_reply_allowed(self):
        got = self.run_js(r'''select("原话");click();opened[0].onOk("这里改成 X");select("另一句");click();opened[1].onOk("");
console.log(JSON.stringify(added));''')
        self.assertEqual(got, [["原话", "这里改成 X"], ["另一句", ""]])

    def test_existing_main_draft_is_never_touched_by_quoting(self):
        got = self.run_js('''t.value="已有\\n";select("原话");click();console.log(JSON.stringify([t.value,opened.length]));''')
        self.assertEqual(got, ["已有\n", 1])

    def test_multiple_quotes_open_one_float_input_each(self):
        got = self.run_js('select("一");click();select("二");click();console.log(JSON.stringify(state()));')
        self.assertEqual(got["opened"], ["一", "二"])
        self.assertEqual(got["inputs"], 0)

    def test_click_revalidates_fast_selection_changes_before_debounce(self):
        got = self.run_js('''select("旧选区");select("新选区",inside,inside,inside,false);click();
console.log(JSON.stringify(opened.map(o=>o.quote)));''')
        self.assertEqual(got, ["新选区"])

    def test_click_rejects_empty_external_and_cross_bubble_before_debounce(self):
        got = self.run_js('''var out=[];[()=>select("",inside,inside,inside,false),
 ()=>select("外部",outside,outside,outside,false),()=>select("跨泡",inside,second,c,false),
 ()=>{selection=null;fire(document,"selectionchange")}].forEach(change=>{
t.value="";select("旧选区");change();click();out.push(t.value);flush()});console.log(JSON.stringify(out));''')
        self.assertEqual(got, [""] * 4)

    def test_mousedown_preserves_selection_and_touch_generated_click_works(self):
        got = self.run_js('''select("手机文字");var blocked=fire(button(),"mousedown"),
touch=fire(button(),"pointerdown",{pointerType:"touch"});
click();console.log(JSON.stringify([blocked,touch,opened.map(o=>o.quote)]));''')
        self.assertEqual(got, [True, True, ["手机文字"]])

    def test_touchend_opens_once_when_webkit_omits_or_later_generates_click(self):
        got = self.run_js('''select("手机原话");var blocked=fire(button(),"touchend"),before=opened.length;
click();console.log(JSON.stringify([blocked,before,opened.length]));''')
        self.assertEqual(got, [True, 1, 1])

    def test_refresh_and_mount_dismiss_but_scroll_and_resize_reposition_same_selection(self):
        got = self.run_js('''var out=[];[()=>hooks.forEach(fn=>fn({})),()=>mounts.forEach(fn=>fn())].forEach(stop=>{
select();stop();flush();click();out.push([visible(),opened.length])});
select();rect.left=50;rect.top=300;rect.bottom=320;fire(document,"scroll");
out.push([visible(),parseFloat(button().style.top)]);
rect.top=400;rect.bottom=420;fire(window,"resize");
out.push([visible(),parseFloat(button().style.top)]);console.log(JSON.stringify(out));''')
        self.assertEqual(got[0], [False, 0])
        self.assertEqual(got[1], [False, 0])
        self.assertEqual(got[2][0], True)
        self.assertGreater(got[2][1], 320)
        self.assertEqual(got[3][0], True)
        self.assertGreater(got[3][1], 420)

    def test_stale_pane_or_detached_bubble_cannot_quote(self):
        got = self.run_js('''select();P="two";click();var a=t.value;P="one";
select();inside.isConnected=false;click();console.log(JSON.stringify([a,t.value]));''')
        self.assertEqual(got, ["", ""])

    def test_refresh_dismissal_survives_late_selectionchange_until_next_gesture(self):
        got = self.run_js('''select();hooks.forEach(fn=>fn({}));fire(document,"selectionchange");flush();
var a=visible();fire(document,"pointerdown",{target:inside});fire(document,"selectionchange");flush();
console.log(JSON.stringify([a,visible()]));''')
        self.assertEqual(got, [False, True])

    def test_multiline_selection_uses_last_line_rect(self):
        got = self.run_js('''select();selection.getRangeAt=()=>({startContainer:inside,endContainer:inside,
commonAncestorContainer:inside,getClientRects:()=>[rect,{left:80,bottom:300,width:20,height:20}]});
fire(document,"selectionchange");flush();console.log(JSON.stringify(parseFloat(button().style.top)));''')
        self.assertGreater(got, 300)

    def test_new_bubbles_work_without_listener_rebinding(self):
        got = self.run_js('select("新回复",second);click();console.log(JSON.stringify(opened.map(o=>o.quote)));')
        self.assertEqual(got, ["新回复"])

    def test_readonly_or_missing_editor_never_offers_quote(self):
        got = self.run_js('''t.readOnly=true;select();var a=visible();t.readOnly=false;t.disabled=true;
select();var b=visible();t=null;select();console.log(JSON.stringify([a,b,visible()]));''')
        self.assertEqual(got, [False] * 3)

    def test_button_below_last_selection_line_and_inside_mobile_viewport(self):
        got = self.run_js('''rect.left=380;rect.bottom=300;select();
console.log(JSON.stringify([visible(),parseFloat(button().style.left),parseFloat(button().style.top)]));''')
        self.assertTrue(got[0])
        self.assertGreaterEqual(got[1], 8)
        self.assertLessEqual(got[1] + 88, 382)
        self.assertGreater(got[2], 300)

    def test_no_room_below_selection_places_button_above_first_line(self):
        got = self.run_js('''rect.top=800;rect.bottom=840;select();
console.log(JSON.stringify([visible(),parseFloat(button().style.top)]));''')
        self.assertTrue(got[0])
        self.assertLessEqual(got[1] + 44, 800)
        self.assertGreaterEqual(got[1], 8)

    def test_offscreen_selection_hides_then_restores_on_scroll_back(self):
        got = self.run_js('''select();rect.top=500;rect.bottom=520;fire(document,"scroll");var a=visible();
rect.top=-200;rect.bottom=-180;fire(document,"scroll");var b=visible();
rect.top=100;rect.bottom=120;fire(document,"scroll");console.log(JSON.stringify([a,b,visible()]));''')
        self.assertEqual(got, [True, False, True])

    def test_bottom_offscreen_restores_when_viewport_grows_or_scrolls_back(self):
        got = self.run_js('''select();rect.top=900;rect.bottom=920;fire(document,"scroll");var a=visible();
window.innerHeight=1000;fire(window,"resize");var b=visible();
window.innerHeight=844;fire(window,"resize");var d=visible();
rect.top=100;rect.bottom=120;fire(document,"scroll");console.log(JSON.stringify([a,b,d,visible()]));''')
        self.assertEqual(got, [False, True, False, True])

    def test_chat_rect_clips_and_pane_switch_does_not_revive(self):
        got = self.run_js('''var calls=0;c.getBoundingClientRect=()=>{calls++;return {left:0,top:0,right:390,bottom:400,width:390,height:400}};
select();rect.top=410;rect.bottom=430;fire(document,"scroll");var a=visible();
P="two";rect.top=100;rect.bottom=120;fire(document,"scroll");var b=visible();P="one";
rect.top=100;rect.bottom=120;fire(document,"scroll");console.log(JSON.stringify([a,b,visible(),calls>0]));''')
        self.assertEqual(got, [False, False, True, True])

    def test_scroll_without_selection_does_not_measure_layout(self):
        got = self.run_js('''var calls=0;c.getBoundingClientRect=()=>{calls++;return {left:0,top:0,right:390,bottom:400}};
selection=null;fire(document,"scroll");fire(window,"resize");console.log(JSON.stringify(calls));''')
        self.assertEqual(got, 0)

    def test_visual_viewport_offsets_keep_button_inside_keyboard_view(self):
        got = self.run_js('''window.visualViewport=Object.assign(el(),{offsetLeft:0,offsetTop:80,width:390,height:400});
rect.bottom=400;select();var a=[visible(),parseFloat(button().style.top)];
rect.bottom=460;select();console.log(JSON.stringify([a,visible()]));''')
        self.assertTrue(got[0][0])
        self.assertGreater(got[0][1], 400)
        self.assertFalse(got[1])

    def test_own_sent_bubble_selection_also_offers_quote(self):
        got = self.run_js('''var mine=el();mine.owner=mine;mine.contains=x=>x===mine||x.owner===mine;
mine.closest=s=>s===".b.me:not(.guest,.pend,.rwcut) .in"?mine:null;
c.contains=x=>x===inside||x===second||x===mine;
select("我自己发的一句话",mine);click();opened[0].onOk("补充说明");
console.log(JSON.stringify([opened.map(o=>o.quote),added]));''')
        self.assertEqual(got, [["我自己发的一句话"], [["我自己发的一句话", "补充说明"]]])


if __name__ == "__main__":
    unittest.main()
