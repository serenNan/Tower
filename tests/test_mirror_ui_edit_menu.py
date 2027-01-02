"""消息编辑与自发消息右键引用入口：接线断言 + Node 行为验证。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tower_app.features.web.chat import mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_history_edit import EDIT_JS
from tower_app.features.web.chat.mirror_ui_edit_menu import EDIT_MENU_CSS, EDIT_MENU_JS

NODE = shutil.which("node")

BEHAVIOR_HARNESS = r'''
const docOn={}, winOn={}, cOn={};
const opened=[], added=[], edits=[], timers=[];
let qtHidden=0, selCleared=0, editAllowed=true, mouseDevice=true, selection=null;
function makeEl(tag, cls=''){
  const e={
    tagName:tag.toUpperCase(), nodeType:1, className:cls, dataset:{}, style:{}, attrs:{},
    children:[], parent:null, isConnected:true, disabled:false, readOnly:false,
    offsetWidth:160, offsetHeight:112, textContent:'', innerText:'',
    setAttribute(k,v){e.attrs[k]=v},
    appendChild(ch){ch.parent=e;e.children.push(ch);return ch},
    remove(){if(e.parent)e.parent.children=e.parent.children.filter(x=>x!==e)},
    addEventListener(n,f){(e._on[n]||(e._on[n]=[])).push(f)},
    _on:{},
    dispatch(n,ev){(e._on[n]||[]).forEach(f=>f(ev))},
    focus(){document.activeElement=e},
    getBoundingClientRect(){return e._rect||{left:20,top:30,right:120,bottom:60,width:100,height:30}},
    contains(x){return x===e||e.children.some(ch=>ch.contains&&ch.contains(x))},
    querySelector(sel){return e._qs?e._qs(sel):null},
    querySelectorAll(sel){return e._qsa?e._qsa(sel):[]},
    matches(sel){return e._matches?e._matches(sel):false},
    closest(sel){return e._closest?e._closest(sel):null},
    click(){if(e.onclick)e.onclick({preventDefault(){},stopPropagation(){}})},
    set innerHTML(v){e._html=v;e.children=[];e.lastChild={textContent:''}},
    get firstChild(){return e.children[0]||null}
  };
  return e;
}
function rwEl(tag,cls,text){const e=makeEl(tag,cls||'');if(text)e.textContent=text;return e}
const body=makeEl('body');
globalThis.document={
  body, activeElement:null,
  createElement:t=>makeEl(t),
  addEventListener(n,f){(docOn[n]||(docOn[n]=[])).push(f)}
};
globalThis.window=globalThis;
globalThis.addEventListener=(n,f)=>{(winOn[n]||(winOn[n]=[])).push(f)};
globalThis.innerWidth=1000; globalThis.innerHeight=700;
globalThis.matchMedia=()=>({matches:mouseDevice});
globalThis.getSelection=()=>selection;
globalThis.setTimeout=(f,ms)=>{const id=timers.length+1;timers.push({id,f,ms,active:true});return id};
globalThis.clearTimeout=id=>{const x=timers.find(i=>i.id===id);if(x)x.active=false};
globalThis.MutationObserver=function(){this.observe=()=>{};this.disconnect=()=>{}};
const mounts=[];
const c=makeEl('div','chat'), t=makeEl('textarea'), f=makeEl('form');
c.addEventListener=(n,f)=>{(cOn[n]||(cOn[n]=[])).push(f)};
function historyEditAllowed(){return editAllowed}
function historyEditPlain(text){return text.replace(/(?:^|\n+)\s*\[附 \d+ 个文件\]\n[\s\S]*$/,'').replace(/^(?:\[Image #\d+\])+/,'')}
function historyEditStart(row,mode){edits.push([row.dataset.id,mode])}
function pdOpen(o){opened.push(o)}
function pdAddQuote(q,v){added.push([q,v])}
function qtHide(){qtHidden++}
function makeBubble({id='m1', sendText=undefined, bodyText='', shots=0, files=0, guest=false, pend=false, rwcut=false, ai=false}={}){
  const row=makeEl('div', ai?'b ai':'b me');
  if(id)row.dataset.id=id;
  if(sendText!==undefined)row.dataset.sendText=sendText;
  const bodyEl=makeEl('div','in'); bodyEl.textContent=bodyText; bodyEl.innerText=bodyText;
  const wm=makeEl('div','wm');
  row.appendChild(bodyEl); row.appendChild(wm);
  const shotEls=Array.from({length:shots},()=>makeEl('a','shot'));
  const fileEls=Array.from({length:files},()=>makeEl('a','sf-file'));
  const isMe=!ai&&!guest&&!pend&&!rwcut&&!!id;
  row._matches=sel=>{
    if(sel.includes('[data-send-text]'))return isMe&&typeof row.dataset.sendText==='string';
    if(sel.includes('.b.me[data-id]'))return isMe;
    return false;
  };
  row._qs=sel=>sel==='.in'?bodyEl:sel==='.wm'?wm:sel==='.tn-edp'?wm.children.find(x=>x.className==='tn-edp')||null:null;
  row._qsa=sel=>sel==='a.shot'?shotEls:sel==='.sf-file'?fileEls:[];
  row._closest=sel=>row.matches(sel)?row:null;
  bodyEl._closest=sel=>sel.includes('.b.me')&&row.matches(sel)?row:null;
  c.appendChild(row);
  return {row, bodyEl, wm};
}
function menuEl(){return body.children.find(x=>x.className==='tn-edmenu')||null}
function menuLabels(){const m=menuEl();return m?m.children.map(b=>b.lastChild.textContent):null}
function rightClick(target,x=120,y=140){
  let prevented=false, stopped=false;
  const ev={target,clientX:x,clientY:y,preventDefault(){prevented=true},stopPropagation(){stopped=true}};
  (cOn.contextmenu||[]).forEach(fn=>fn(ev));
  return {prevented,stopped};
}
function fireDoc(n,ev){(docOn[n]||[]).forEach(fn=>fn(ev))}
'''


class TestEditMenuWiring(unittest.TestCase):
    def test_js_css_wired_once_into_sessions_page(self):
        self.assertTrue(EDIT_MENU_JS)
        self.assertTrue(EDIT_MENU_CSS)
        self.assertEqual(ui.JS.count(EDIT_MENU_JS), 1)
        self.assertIn(EDIT_MENU_CSS, ui.CSS)

    def test_only_own_sent_bubbles_get_button_and_excluded_classes(self):
        js = EDIT_MENU_JS
        self.assertIn(".b.me[data-send-text][data-id]", js)
        self.assertIn(".tn-edp", js)
        self.assertIn(".tn-edmenu", js)
        for bad in (".guest", ".pend", ".rwcut"):
            self.assertIn(bad, js)
        self.assertIn("historyEditAllowed", js)
        self.assertNotIn('querySelectorAll(".b[', js)

    def test_button_and_menu_contract(self):
        self.assertIn(".tn-edp", EDIT_MENU_CSS)
        self.assertIn(".tn-edmenu", EDIT_MENU_CSS)
        self.assertIn("historyEditStart", EDIT_MENU_JS)
        for mode in ("copy", "rewind"):
            self.assertIn(mode, EDIT_MENU_JS)
        for label in ("引用", "编辑重发", "编辑回退"):
            self.assertIn(label, EDIT_MENU_JS)
        self.assertIn("mounts.push", EDIT_MENU_JS)
        self.assertIn("MutationObserver", EDIT_MENU_JS)

    def test_mobile_pointerdown_long_press_without_blocking_scroll(self):
        js = EDIT_MENU_JS
        self.assertIn("pointerdown", js)
        self.assertIn("pointerup", js)
        self.assertIn("pointercancel", js)
        self.assertIn("pointermove", js)
        self.assertIn("touch", js)
        self.assertIn("setTimeout", js)
        self.assertNotIn("touch-action:none", EDIT_MENU_CSS)
        self.assertNotIn("user-select:none", EDIT_MENU_CSS.split(".tn-edp", 1)[0])


@unittest.skipUnless(NODE, "需要 node 执行自发消息右键行为测试")
class TestSelfMessageContextMenuBehavior(unittest.TestCase):
    def run_js(self, body):
        code = BEHAVIOR_HARNESS + EDIT_MENU_JS + "\nmounts.forEach(fn=>fn());\nlet out;\n" + body + "\nconsole.log(JSON.stringify(out));"
        proc = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def test_right_click_own_text_message_quotes_and_clamps_viewport(self):
        got = self.run_js(r'''
const {bodyEl}=makeBubble({id:'m1',sendText:'〔语音〕帮我看下这个配置'});
const res=rightClick(bodyEl,980,690);
const labels=menuLabels();
const pos=[menuEl().style.left,menuEl().style.top];
menuEl().children[0].click();
opened[0].onOk('按新规则改');
out={res,labels,pos,quote:opened[0].quote,anchor:opened[0].anchor,added,menuAfter:menuLabels(),qtHidden};
''')
        self.assertEqual(got["res"], {"prevented": True, "stopped": True})
        self.assertEqual(got["labels"], ["引用", "编辑重发", "编辑回退"])
        self.assertEqual(got["pos"], ["834px", "582px"])
        self.assertEqual(got["quote"], "帮我看下这个配置")
        self.assertEqual(got["anchor"], {"left": 980, "top": 690, "right": 980, "bottom": 690})
        self.assertEqual(got["added"], [["帮我看下这个配置", "按新规则改"]])
        self.assertIsNone(got["menuAfter"])
        self.assertGreaterEqual(got["qtHidden"], 1)

    def test_macos_right_click_auto_word_selection_still_quotes_whole_message(self):
        got = self.run_js(r'''
const {bodyEl}=makeBubble({id:'m_mac',sendText:'第1条「确认」：同意开干（建议）'});
const txtNode={nodeType:3,parentElement:bodyEl};
// 1. 模拟 macOS 右键自动选词：pointerdown(button=2) 时无选区，随后浏览器在 contextmenu 前自动选中「同意」
selection={rangeCount:0,isCollapsed:true,toString:()=>''};
fireDoc('pointerdown',{button:2,target:bodyEl});
selection={
  rangeCount:1,isCollapsed:false,toString:()=>'同意',
  getRangeAt:()=>({startContainer:txtNode,endContainer:txtNode,commonAncestorContainer:bodyEl}),
  removeAllRanges:()=>{selCleared++;selection=null}
};
rightClick(bodyEl,200,200);
menuEl().children[0].click();
const wholeQuote=opened[0].quote;

// 2. 模拟用户先手动拖选「同意开干」再右键：pointerdown(button=2) 时已有选区
selection={
  rangeCount:1,isCollapsed:false,toString:()=>'同意开干',
  getRangeAt:()=>({startContainer:txtNode,endContainer:txtNode,commonAncestorContainer:bodyEl}),
  removeAllRanges:()=>{selCleared++;selection=null}
};
fireDoc('pointerdown',{button:2,target:bodyEl});
rightClick(bodyEl,200,200);
menuEl().children[0].click();
const manualSelQuote=opened[1].quote;
out={wholeQuote,manualSelQuote};
''')
        self.assertEqual(got, {
            "wholeQuote": "第1条「确认」：同意开干（建议）",
            "manualSelQuote": "同意开干",
        })

    def test_right_click_prefers_selected_text_inside_own_bubble(self):
        got = self.run_js(r'''
const {bodyEl}=makeBubble({id:'m2',sendText:'整句内容包含很多细节',shots:1});
const txtNode={nodeType:3,parentElement:bodyEl};
selection={
  rangeCount:1,isCollapsed:false,toString:()=>' 很多细节 ',
  getRangeAt:()=>({startContainer:txtNode,endContainer:txtNode,commonAncestorContainer:bodyEl}),
  removeAllRanges:()=>{selCleared++;selection=null}
};
rightClick(bodyEl,200,200);
menuEl().children[0].click();
out={quote:opened[0].quote,selCleared};
''')
        self.assertEqual(got, {"quote": "很多细节", "selCleared": 1})

    def test_media_and_attachment_messages_include_readable_summary(self):
        got = self.run_js(r'''
const a=makeBubble({id:'a',sendText:'[Image #1]这个模型选择是不是不太对?\n\n[附 1 个文件]\n/tmp/a.png',shots:1});
const b=makeBubble({id:'b',sendText:'[Image #1][Image #2]',shots:2});
const d=makeBubble({id:'d',sendText:'',shots:1});
const e=makeBubble({id:'e',sendText:'[附 1 个文件]\n/tmp/spec.pdf',files:1});
const longMsg=makeBubble({id:'l',bodyText:'超长正文降级读取'});
const res=[];
[a,b,d,e,longMsg].forEach(x=>{
  rightClick(x.bodyEl,100,100);
  const lbs=menuLabels();
  menuEl().children[0].click();
  res.push({id:x.row.dataset.id,lbs,q:opened[opened.length-1].quote});
});
out=res;
''')
        self.assertEqual(got[0], {"id": "a", "lbs": ["引用", "编辑重发", "编辑回退"], "q": "这个模型选择是不是不太对?\n（含 1 张图片）"})
        self.assertEqual(got[1], {"id": "b", "lbs": ["引用", "编辑重发", "编辑回退"], "q": "（图片消息，共 2 张）"})
        self.assertEqual(got[2], {"id": "d", "lbs": ["引用"], "q": "（图片消息）"})
        self.assertEqual(got[3], {"id": "e", "lbs": ["引用", "编辑重发", "编辑回退"], "q": "（附件消息）"})
        self.assertEqual(got[4], {"id": "l", "lbs": ["引用"], "q": "超长正文降级读取"})

    def test_guest_pending_ai_links_and_readonly_do_not_hijack(self):
        got = self.run_js(r'''
const guest=makeBubble({id:'g',sendText:'访客说',guest:true});
const pend=makeBubble({id:'p',sendText:'发送中',pend:true});
const ai=makeBubble({id:'ai',sendText:'回复',ai:true});
const own=makeBubble({id:'o',sendText:'自己说'});
const link=makeEl('a'); link._closest=sel=>sel.includes('a')?link:own.row.matches(sel)?own.row:null;
const r1=rightClick(guest.bodyEl).prevented;
const r2=rightClick(pend.bodyEl).prevented;
const r3=rightClick(ai.bodyEl).prevented;
const r4=rightClick(link).prevented;
editAllowed=false; t.readOnly=true;
const r5=rightClick(own.bodyEl).prevented;
out=[r1,r2,r3,r4,r5,menuLabels()];
''')
        self.assertEqual(got, [False, False, False, False, False, None])

    def test_imgmenu_hook_quotes_own_bubble_only(self):
        got = self.run_js(r'''
const own=makeBubble({id:'m1',sendText:'看这张图',shots:1});
const ai=makeBubble({id:'ai1',sendText:'AI 的图',shots:1,ai:true});
const ownImg=makeEl('img'); ownImg._closest=sel=>own.row.matches(sel)?own.row:null;
const aiImg=makeEl('img'); aiImg._closest=sel=>ai.row.matches(sel)?ai.row:null;
const h1=window.tnSelfMsgQuote(ownImg,{left:50,top:60,right:50,bottom:60});
const h2=window.tnSelfMsgQuote(aiImg,{left:50,top:60,right:50,bottom:60});
h1.run();
out={label:h1.label,aiHook:h2,quote:opened[0].quote,anchor:opened[0].anchor};
''')
        self.assertEqual(got, {
            "label": "引用这条消息",
            "aiHook": None,
            "quote": "看这张图\n（含 1 张图片）",
            "anchor": {"left": 50, "top": 60, "right": 50, "bottom": 60},
        })

    def test_keyboard_wheel_and_touchmove_keep_long_press_intact(self):
        got = self.run_js(r'''
const {row,bodyEl}=makeBubble({id:'m1',sendText:'键盘测试'});
rightClick(bodyEl,100,100);
let s1=false; fireDoc('keydown',{key:'ArrowDown',preventDefault(){s1=true},stopImmediatePropagation(){}});
const focusedIdx=menuEl().children.indexOf(document.activeElement);
fireDoc('keydown',{key:'Enter',preventDefault(){},stopImmediatePropagation(){}});
rightClick(bodyEl,100,100);
fireDoc('wheel',{});
const afterWheel=menuLabels();
selection={isCollapsed:true};
(cOn.pointerdown||[]).forEach(fn=>fn({pointerType:'touch',isPrimary:true,clientX:10,clientY:10,target:{closest:sel=>sel.includes('.b.me')?row:null}}));
fireDoc('touchmove',{});
const pressStillActive=timers.some(x=>x.active);
out={s1,focusedIdx,edits,afterWheel,pressStillActive};
''')
        self.assertEqual(got, {
            "s1": True,
            "focusedIdx": 1,
            "edits": [["m1", "copy"]],
            "afterWheel": None,
            "pressStillActive": True,
        })


if __name__ == "__main__":
    unittest.main()
