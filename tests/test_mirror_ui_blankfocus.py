"""沿用 Node 执行 BF_JS：常驻聚焦、正文选区、交互、导航与输入法保护。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_blankfocus import BF_JS

NODE = shutil.which("node")
SETUP = r'''
var mounts=[],timers=[],coarse=false,selected=false,focuses=0,inputs=0,keys=[],modal=false;
var location={href:"http://localhost/s/one",search:"",pathname:"/s/one"},P="one";
function node(tag="DIV",selectors=[]){return {tagName:tag,isConnected:true,hidden:false,dataset:{},
 listeners:{},classList:{contains:k=>false},getClientRects:()=>[{}],
 closest:function(s){return s.split(",").some(k=>selectors.includes(k))?this:null},
 addEventListener:function(k,fn){(this.listeners[k]||(this.listeners[k]=[])).push(fn)},
 dispatchEvent:function(e){e.target=this;(this.listeners[e.type]||[]).forEach(fn=>fn(e));return !e.defaultPrevented},
 focus:function(opts){document.activeElement=this;focuses++;this.options=opts;selected=false},
 getBoundingClientRect:()=>({top:0})}}
var document=node(),window=node(),body=node("BODY");document.body=body;document.activeElement=body;
document.hidden=false;window.getSelection=()=>({isCollapsed:!selected,toString:()=>selected?"正文":""});
function matchMedia(q){return {matches:q.includes("coarse")?coarse:q.includes("fine")?!coarse:true}}
function setTimeout(fn){timers.push(fn)}
function flush(){var jobs=timers.splice(0);jobs.forEach(fn=>fn())}
function Event(type,opts={}){Object.assign(this,opts);this.type=type;this.preventDefault=function(){this.defaultPrevented=true}}
var KeyboardEvent=Event,InputEvent=Event,ClipboardEvent=Event;
var main=node("MAIN",[".main"]),chat=node(),form=node("FORM"),t=node("TEXTAREA");
main.dataset.pid=P;t.value="draft";t.selectionStart=t.selectionEnd=2;t.selectionDirection="none";
t.setSelectionRange=function(s,e,d){this.selectionStart=s;this.selectionEnd=e;this.selectionDirection=d};
t.setRangeText=function(v,s,e){this.value=this.value.slice(0,s)+v+this.value.slice(e);this.setSelectionRange(s+v.length,s+v.length)};
t.addEventListener("input",()=>inputs++);t.addEventListener("keydown",e=>keys.push([e.key,!!e.shiftKey]));
main.querySelector=s=>s==="#txt"?t:s==="#say"?form:s==="#chat"?chat:null;
document.getElementById=id=>id==="main"?main:id==="txt"?t:null;
document.querySelector=s=>s==="#main"?main:s.includes("#txt")?t:null;
document.querySelectorAll=s=>modal?[node("DIV")]:[];
var content=node("P",[".b",".in"]),button=node("BUTTON",["button"]),search=node("INPUT",["input"]);
content.closest=s=>s===".main"?main:null;content.getBoundingClientRect=()=>({top:10});
function emit(type,extra={},host=document){var e=new Event(type,Object.assign({target:content,button:0,
 pointerId:1,pointerType:"mouse",isPrimary:true,clientX:10,clientY:20,detail:1},extra));
 host.dispatchEvent=function(ev){(this.listeners[ev.type]||[]).forEach(fn=>fn(ev));return !ev.defaultPrevented};
 host.dispatchEvent(e);return !!e.defaultPrevented}
function click(target=content){emit("pointerdown",{target});emit("pointerup",{target});emit("click",{target})}
function key(k,extra={}){return emit("keydown",Object.assign({target:document.activeElement,key:k},extra))}
function mount(){mounts.forEach(fn=>fn());flush()}
function state(){return {focus:document.activeElement===t,selected,value:t.value,pos:t.selectionStart,inputs,keys,focuses}}
'''


class BlankFocusWiringTest(unittest.TestCase):
    def test_uses_existing_delegate_once(self):
        self.assertEqual(ui.JS.count(BF_JS), 1)
        self.assertIn("if(!window.__tnBlankFocus)", BF_JS)
        self.assertIn("focus({preventScroll:true})", BF_JS)


@unittest.skipUnless(NODE, "需要 node 执行前端脚本")
class BlankFocusBehaviorTest(unittest.TestCase):
    def run_js(self, actions):
        result = subprocess.run([NODE, "-e", SETUP + BF_JS + "\n" + actions],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_body_bubble_tool_header_and_blank_click_keep_caret_and_draft(self):
        got = self.run_js('''
var out=[];[content,node("PRE"),node("SUMMARY"),node("H1"),body].forEach(x=>{
 document.activeElement=body;click(x);flush();out.push([document.activeElement===t,t.value,t.selectionStart,t.options])});
console.log(JSON.stringify(out));''')
        self.assertEqual(got, [[True, "draft", 2, {"preventScroll": True}]] * 5)

    def test_drag_selection_survives_click_and_shortcuts(self):
        got = self.run_js('''
selected=true;click();flush();["c","a","ArrowLeft","Home"].forEach(k=>key(k,{metaKey:k.length===1}));
console.log(JSON.stringify(state()));''')
        self.assertFalse(got["focus"])
        self.assertTrue(got["selected"])
        self.assertEqual(got["value"], "draft")

    def test_first_printable_character_and_unicode_are_inserted_once(self):
        for char in ("x", "中", "😀"):
            with self.subTest(char=char):
                got = self.run_js('selected=true;key(' + json.dumps(char) + ');console.log(JSON.stringify(state()));')
                self.assertTrue(got["focus"])
                self.assertEqual(got["value"], "dr" + char + "aft")
                self.assertEqual(got["inputs"], 1)

    def test_backspace_and_enter_reuse_reply_behavior(self):
        got = self.run_js('''selected=true;var a=key("Backspace");document.activeElement=body;
selected=true;var b=key("Enter");console.log(JSON.stringify([a,b,state()]));''')
        self.assertEqual(got[:2], [True, True])
        self.assertEqual(got[2]["value"], "daft")
        self.assertEqual(got[2]["keys"], [["Enter", False]])

    def test_shift_enter_inserts_newline_instead_of_synthetic_default(self):
        got = self.run_js('selected=true;key("Enter",{shiftKey:true});console.log(JSON.stringify(state()));')
        self.assertEqual(got["value"], "dr\naft")
        self.assertEqual(got["inputs"], 1)
        self.assertEqual(got["keys"], [])

    def test_inactive_iframe_does_not_autofocus(self):
        got = self.run_js('document.hasFocus=()=>false;mount();click();flush();console.log(JSON.stringify(state()));')
        self.assertFalse(got["focus"])

    def test_keyboard_activation_of_focused_control_is_untouched(self):
        got = self.run_js('document.activeElement=button;var blocked=key("Enter");console.log(JSON.stringify([blocked,state()]));')
        self.assertFalse(got[0])
        self.assertEqual(got[1]["value"], "draft")

    def test_backspace_does_not_split_surrogate_pair(self):
        got = self.run_js('t.value="a😀b";t.selectionStart=t.selectionEnd=3;selected=true;key("Backspace");console.log(JSON.stringify(state()));')
        self.assertEqual(got["value"], "ab")

    def test_paste_shortcut_focuses_before_default_and_paste_event_inserts(self):
        got = self.run_js('''selected=true;var blocked=key("v",{metaKey:true});var focused=document.activeElement===t;
document.activeElement=body;selected=true;
var pasted=emit("paste",{clipboardData:{getData:()=>"粘贴",items:[]}});
console.log(JSON.stringify([blocked,focused,pasted,state()]));''')
        self.assertEqual(got[:3], [False, True, True])
        self.assertEqual(got[3]["value"], "dr粘贴aft")
        self.assertEqual(got[3]["inputs"], 1)

    def test_attachment_paste_handler_can_cancel_text_fallback(self):
        got = self.run_js('''t.addEventListener("paste",e=>e.preventDefault());selected=true;
emit("paste",{clipboardData:{getData:()=>"不该插入",items:[{kind:"file"}]}});
console.log(JSON.stringify(state()));''')
        self.assertTrue(got["focus"])
        self.assertEqual(got["value"], "draft")
        self.assertEqual(got["inputs"], 0)

    def test_control_action_runs_before_focus_and_editor_is_protected(self):
        got = self.run_js('''
document.activeElement=button;click(button);var before=document.activeElement===button;flush();
var after=document.activeElement===t;document.activeElement=button;click(button);
document.activeElement=search;flush();key("x");console.log(JSON.stringify([before,after,document.activeElement===search,t.value]));''')
        self.assertEqual(got, [True, True, True, "draft"])

    def test_all_other_editors_and_dialogs_are_protected(self):
        got = self.run_js('''var out=[];[search,node("TEXTAREA"),node("SELECT"),
Object.assign(node(),{isContentEditable:true}),node("BUTTON",["dialog","[role=dialog]"])].forEach(x=>{
document.activeElement=x;selected=true;click(x);flush();key("x");emit("paste",{target:x});emit("compositionstart",{target:x});
emit("compositionend",{target:x});out.push([document.activeElement===x,t.value])});console.log(JSON.stringify(out));''')
        self.assertEqual(got, [[True, "draft"]] * 5)

    def test_dialog_inside_closed_details_does_not_block_focus(self):
        # 收起的 <details> 里的弹层（如机器状态）仍有布局框，但用户看不见，不算开着。
        got = self.run_js('''var panel=node("SECTION",["details:not([open])"]),opened=node("SECTION");
var out=[];[panel,opened].forEach(x=>{document.querySelectorAll=()=>[x];document.activeElement=body;
click();flush();out.push(document.activeElement===t)});console.log(JSON.stringify(out));''')
        self.assertEqual(got, [True, False])

    def test_window_focus_visibility_mount_and_selection_guards(self):
        got = self.run_js('''mount();var a=document.activeElement===t;document.activeElement=body;
emit("focus",{},window);flush();var b=document.activeElement===t;document.activeElement=body;
document.hidden=true;emit("visibilitychange");flush();var c=document.activeElement===body;
document.hidden=false;emit("visibilitychange");flush();var d=document.activeElement===t;
document.activeElement=body;selected=true;emit("focus",{},window);flush();
console.log(JSON.stringify([a,b,c,d,selected,document.activeElement===body]));''')
        self.assertEqual(got, [True] * 6)

    def test_pending_restore_cancels_on_navigation_and_nonchat_views(self):
        got = self.run_js('''var out=[];[()=>{P="two"},()=>{location.href="/todo"},
()=>{main.classList.contains=k=>k==="busy"},()=>{main.dataset.view="diff"},()=>{t.isConnected=false}].forEach(change=>{
P="one";location.href="http://localhost/s/one";main.dataset.view="chat";main.classList.contains=()=>false;t.isConnected=true;
document.activeElement=body;click();change();flush();out.push(document.activeElement===body)});
console.log(JSON.stringify(out));''')
        self.assertEqual(got, [True] * 5)

    def test_visible_modal_disabled_reply_and_native_typing_are_untouched(self):
        got = self.run_js('''modal=true;click();flush();key("x");var a=focuses===0;modal=false;
t.disabled=true;click();flush();key("x");var b=focuses===0;t.disabled=false;
document.activeElement=t;key("x",{target:t});console.log(JSON.stringify([a,b,t.value,inputs]));''')
        self.assertEqual(got, [True, True, "draft", 0])

    def test_open_session_menu_keeps_focus(self):
        """右键菜单里点通知开关后菜单还开着：光标不能被拉回输入框，否则 Esc 关不掉菜单。"""
        out = self.run_js('''let open=true;document.querySelectorAll=s=>open&&s.split(",").includes(".lt-menu[role=menu]")?[node()]:[];
click(button);flush();const kept=state().focus;open=false;click();flush();console.log(JSON.stringify([kept,state().focus]))''')
        self.assertEqual(out, [False, True])

    def test_touch_does_not_autofocus_but_external_keyboard_can_type(self):
        got = self.run_js('''coarse=true;mount();click();emit("focus",{},window);emit("visibilitychange");flush();
var a=focuses===0;selected=true;key("x");console.log(JSON.stringify([a,state()]));''')
        self.assertTrue(got[0])
        self.assertTrue(got[1]["focus"])
        self.assertEqual(got[1]["value"], "draftx")

    def test_ime_preparation_and_start_then_no_focus_during_composition(self):
        got = self.run_js('''selected=true;key("Process",{keyCode:229});var a=document.activeElement===t;
document.activeElement=body;emit("compositionstart",{target:body});var b=document.activeElement===t;
document.activeElement=body;click();emit("focus",{},window);key("x",{isComposing:true});flush();
var c=document.activeElement===body;emit("compositionend");click();flush();
console.log(JSON.stringify([a,b,c,document.activeElement===t,t.value]));''')
        self.assertEqual(got, [True, True, True, True, "draft"])

    def test_arrival_focuses_while_cached_content_is_still_refreshing(self):
        """秒显旧内容时页面同时标着加载中：以前唯一一次聚焦被它挡掉，之后没人再试。"""
        got = self.run_js("""var on=["busy","seen"];main.classList.contains=k=>on.includes(k);mount();var a=state().focus;
document.activeElement=body;P="two";on=["busy"];mount();console.log(JSON.stringify([a,t.options,state().focus]))""")
        self.assertEqual(got, [True, {"preventScroll": True}, False])  # 只有 busy：眼前还是上一条会话

    def test_arrival_ignores_leftover_selection_but_same_session_repaint_does_not(self):
        got = self.run_js("""selected=true;mount();var a=state().focus;document.activeElement=body;selected=true;mount();
console.log(JSON.stringify([a,state().focus,selected]))""")
        self.assertEqual(got, [True, False, True])

    def test_arrival_never_steals_from_search_editors_or_overlays_or_touch(self):
        got = self.run_js("""var out=[];function to(f){document.activeElement=body;P=P+"x";f();mount();out.push(document.activeElement===t);
document.querySelectorAll=()=>[];coarse=false;document.hasFocus=()=>true}
to(()=>{});to(()=>{document.activeElement=search});to(()=>{coarse=true});
[".cs-bar","[role=dialog]",".cfm",".lb"].forEach(k=>to(()=>{document.querySelectorAll=s=>s.split(",").includes(k)?[node()]:[]}));
to(()=>{document.hasFocus=()=>false;window.parent=window});console.log(JSON.stringify(out))""")
        self.assertEqual(got, [True] + [False] * 7)

    def test_arrival_skips_sleeping_and_unsendable_sessions(self):
        got = self.run_js("""var out=[],q=main.querySelector;t.form=form;[()=>{form.dataset.canSend="0"},()=>{form.dataset.canSend="1"},
()=>{main.querySelector=s=>s==="[data-sl-state=sleeping]"?node():q(s)}].forEach(f=>{document.activeElement=body;P+="x";f();mount();out.push(state().focus)});
document.activeElement=body;mount();out.push(state().focus);  // 同一条休眠会话重绘，也不聚焦
console.log(JSON.stringify(out))""")
        self.assertEqual(got, [False, True, False, False])

    def test_embedded_session_takes_focus_only_when_the_outer_page_asks(self):
        got = self.run_js("""var frame=node("IFRAME"),outer=node();window.top=window;outer.activeElement=body;outer.hasFocus=()=>true;outer.querySelectorAll=()=>[];
var ow={document:outer};ow.parent=ow;window.parent=ow;window.frameElement=frame;document.hasFocus=()=>false;var out=[];
function ask(f){document.activeElement=body;outer.activeElement=body;outer.querySelectorAll=()=>[];f();window.tnInputFocus();flush();out.push(state().focus)}
mount();out.push(state().focus);ask(()=>{});ask(()=>{outer.activeElement=frame});ask(()=>{outer.activeElement=search});ask(()=>{outer.activeElement=node("IFRAME")});
ask(()=>{outer.querySelectorAll=()=>[node()]});ask(()=>{outer.querySelectorAll=()=>[node("SECTION",["details:not([open])"])]});
// 机器人页又盖在会话页上：最外层在打字就不抢，没在打字才给
var top=node();top.activeElement=body;top.querySelectorAll=()=>[];top.hasFocus=()=>true;outer.hasFocus=()=>false;
var topWin={document:top};topWin.parent=topWin;window.parent={document:outer,parent:topWin,frameElement:node("IFRAME")};
ask(()=>{});ask(()=>{top.activeElement=search});
var now=Date.now;document.activeElement=body;window.tnInputFocus();Date.now=()=>now()+6000;flush();out.push(state().focus);  // 迟到的不算
console.log(JSON.stringify(out))""")
        self.assertEqual(got, [False, True, True, False, False, False, True, True, False, False])


if __name__ == "__main__":
    unittest.main()
