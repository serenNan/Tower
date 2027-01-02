"""待发列表与悬浮小输入框：用 node 跑注入的 JS 片段，假 DOM / localStorage，不碰真实会话。"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_pending as pend

NODE = shutil.which("node")

SETUP = r'''
class El{constructor(tag){this.tagName=(tag||"div").toUpperCase();this.className="";this.children=[];this.parentNode=null;this.dataset={};this.style={};this.hidden=false;this.value="";this.ev={};this._attr={};this.disabled=false;this._text="";this.title=""}
 get classList(){const x=this;return{contains:k=>x.className.split(" ").includes(k),add:k=>{if(!x.classList.contains(k))x.className=(x.className+" "+k).trim()},remove:k=>{x.className=x.className.split(" ").filter(a=>a&&a!==k).join(" ")},toggle:(k,on)=>on?x.classList.add(k):x.classList.remove(k)}}
 get firstChild(){return this.children[0]||null}
 get textContent(){return this._text+this.children.map(y=>y.textContent).join("")}
 set textContent(v){this._text=String(v);this.children.forEach(y=>y.parentNode=null);this.children=[]}
 appendChild(y){if(y.parentNode)y.remove();this.children.push(y);y.parentNode=this;return y}
 insertBefore(y,ref){if(y.parentNode)y.remove();const i=this.children.indexOf(ref);this.children.splice(i<0?this.children.length:i,0,y);y.parentNode=this;return y}
 remove(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(z=>z!==this);this.parentNode=null}
 get isConnected(){return this===document.body||(!!this.parentNode&&this.parentNode.isConnected)}
 contains(y){while(y){if(y===this)return true;y=y.parentNode}return false}
 matches(q){const p=q.split(".");return (!p[0]||this.tagName===p[0].toUpperCase())&&p.slice(1).every(k=>this.classList.contains(k))}
 querySelectorAll(q){const out=[];for(const y of this.children){if(y.matches(q))out.push(y);out.push(...y.querySelectorAll(q))}return out}
 querySelector(q){return this.querySelectorAll(q)[0]||null}
 setAttribute(k,v){this._attr[k]=String(v)} getAttribute(k){return k in this._attr?this._attr[k]:null}
 addEventListener(k,fn){(this.ev[k]=this.ev[k]||[]).push(fn)}
 dispatchEvent(e){e.target=e.target||this;e.defaultPrevented=false;e.preventDefault=()=>{e.defaultPrevented=true};e.stopPropagation=e.stopImmediatePropagation=()=>{e.stopped=true};
  (this.ev[e.type]||[]).forEach(f=>f(e));return e}
 focus(){document.activeElement=this;focusLog.push(this)} blur(){if(document.activeElement===this)document.activeElement=null}
 getBoundingClientRect(){return{left:10,top:300,right:110,bottom:320,width:100,height:20}}
 get offsetWidth(){return parseFloat(this.style.width)||300} get offsetHeight(){return 90}
}
var focusLog=[],document=new El("html");document.body=new El("body");document.createElement=t=>new El(t);document.activeElement=null;
var window=Object.assign(new El(),{innerWidth:1000,innerHeight:800}),navigator={},readyCalls=0,refreshCalls=0,hooks=[],mounts=[],P="a",note={textContent:""};
var _LS={},lsFail=false,localStorage={getItem:k=>{if(lsFail)throw Error("no");return k in _LS?_LS[k]:null},setItem:(k,v)=>{if(lsFail)throw Error("no");_LS[k]=String(v)},removeItem:k=>{if(lsFail)throw Error("no");delete _LS[k]}};
var coarse=false;function matchMedia(){return{matches:coarse}}
var c=new El(),f=new El("form"),t=new El("textarea");document.body.appendChild(c);document.body.appendChild(f);f.dataset.tok="x";
function ready(){readyCalls++}function awRefresh(){refreshCalls++}function gap(){return 0}function down(){}
var awStates=Object.create(null),latest=null;function awLatest(){return latest}
function setTimeout(fn){fn();return 1}function clearTimeout(){}
function Event(type,o){this.type=type}
function pop(){return document.body.querySelector(".pdpop")}
function inp(){return pop().querySelector(".pdin")}
function ok(){return pop().querySelector(".pdok")}
function key(el,k,x){return el.dispatchEvent(Object.assign({type:"keydown",key:k},x||{}))}
function rows(){const b=f.parentNode.querySelector(".pdlist");return b?b.querySelectorAll(".pdi"):[]}
function box(){return f.parentNode.querySelector(".pdlist")}
function mountAll(){mounts.forEach(fn=>fn())}
var A1={kind:"aw",bid:"m1",n:"1",head:"第1条「后台命令怎么做」：",text:"1. 后台命令怎么做？",reply:"只做看输出末尾"};
var A2={kind:"aw",bid:"m1",n:"2",head:"第2条「部署」：",text:"2. 部署",reply:"部"};
'''


@unittest.skipUnless(NODE, "需要 node")
class PendingTest(unittest.TestCase):
    def run_js(self, action, mount=True):
        src = SETUP + pend.PEND_JS + ("\nmountAll();\n" if mount else "\n") + action
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    # ---- 讲解页批注 -> 待发列表（window.tnComposer）----
    def test_record_does_not_pick_up_ordinary_pending_instructions(self):
        got = self.run_js('''_LS["tn-pend-a"]=JSON.stringify([A1]);
function scTopic(){return {key:"hc:2026-12-20",identity:"health"}}
mountAll();var before=pdItems().length;pdAddTask("问睡眠");
console.log(JSON.stringify([before,pdItems().length,JSON.parse(_LS["tn-pend-a"])[0].bid]));''', mount=False)
        self.assertEqual(got, [0, 1, 'm1'])

    def test_composer_add_quote_goes_to_pending_with_doc_source(self):
        got = self.run_js(r'''document.body.appendChild(t);var ok1=window.tnComposer.addQuote("原文一句","改成 X","方案与效果"),it=pdItems();
console.log(JSON.stringify([ok1,it.length,it[0].kind,it[0].text,it[0].reply,readyCalls>0,JSON.parse(_LS["tn-pend-a"]).length,pdCompose(it,"")]))''')
        self.assertEqual(got, [True, 1, "quote", "[讲解页《方案与效果》]\n原文一句", "改成 X", True, 1,
                               "〔引用〕\n> [讲解页《方案与效果》]\n> 原文一句\n\n改成 X"])

    def test_composer_without_source_and_blank_text(self):
        got = self.run_js(r'''document.body.appendChild(t);var a=window.tnComposer.addQuote("无来源","批注"),b=window.tnComposer.addQuote("   ","x"),it=pdItems();
console.log(JSON.stringify([a,b,it.length,it[0].text]))''')
        self.assertEqual(got, [True, False, 1, "无来源"])

    # ---- 来源标记：会话 = Lucide message-square，讲解页 = Lucide book-open（讲解页带标题）----
    CHAT_PATH = "M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z"
    BOOK_PATH = "M12 5v16"

    def test_source_recorded_on_new_items(self):
        got = self.run_js(r'''document.body.appendChild(t);pdAddQuote("会话里选的","");window.tnComposer.addQuote("讲解页里选的","改","方案与效果");
console.log(JSON.stringify(pdItems().map(x=>[x.src,x.doc||""])))''')
        self.assertEqual(got, [["chat", ""], ["doc", "方案与效果"]])

    def test_row_shows_icon_and_label_per_source(self):
        got = self.run_js(r'''document.body.appendChild(t);pdAddQuote("会话里选的","");window.tnComposer.addQuote("讲解页里选的","","方案与效果");
console.log(JSON.stringify(rows().map(r=>{var ic=r.querySelector(".pdic");return[ic.textContent,ic.querySelector(".pdsv").innerHTML,r.querySelector(".pdt").textContent,r.querySelector(".pdm").title]})))''')
        (a_lab, a_svg, a_txt, a_title), (b_lab, b_svg, b_txt, b_title) = got
        self.assertEqual((a_lab, a_txt), ("会话", "“会话里选的”"))
        self.assertIn(self.CHAT_PATH, a_svg)
        self.assertIn("来源：会话", a_title)
        self.assertEqual((b_lab, b_txt), ("讲解页·方案与效果", "“讲解页里选的”"))  # 标题进标签，正文不再重复「[讲解页《…》]」前缀
        self.assertIn(self.BOOK_PATH, b_svg)
        self.assertIn("来源：讲解页《方案与效果》", b_title)

    def test_legacy_items_without_source_field_infer_or_default(self):
        got = self.run_js(r'''_LS["tn-pend-a"]=JSON.stringify([{id:"o1",kind:"quote",text:"[讲解页《旧页》]\n旧批注原文",reply:"改"},{id:"o2",kind:"quote",text:"老引用",reply:""},{id:"o3",kind:"quote",text:"怪值",reply:"",src:"zzz"}]);
pdMem={};mountAll();console.log(JSON.stringify([rows().map(r=>[r.querySelector(".pdic").textContent,r.querySelector(".pdt").textContent]),pdCompose(pdItems(),"")]))''', mount=False)
        self.assertEqual(got[0], [["讲解页·旧页", "“旧批注原文”"], ["会话", "“老引用”"], ["会话", "“怪值”"]])
        self.assertIn("〔引用〕\n> [讲解页《旧页》]\n> 旧批注原文\n\n改", got[1])  # 旧数据的合成文字不变

    def test_legacy_prefix_with_closing_bracket_in_title(self):
        got = self.run_js(r'''_LS["tn-pend-a"]=JSON.stringify([{id:"o1",kind:"quote",text:"[讲解页《方案《终稿》版》]\n原文一句",reply:""}]);
pdMem={};mountAll();console.log(JSON.stringify(rows().map(r=>[r.querySelector(".pdic").textContent,r.querySelector(".pdt").textContent])))''', mount=False)
        self.assertEqual(got, [["讲解页·方案《终稿》版", "“原文一句”"]])

    def test_compose_unchanged_for_chat_and_doc(self):
        got = self.run_js(r'''document.body.appendChild(t);pdAddQuote("甲","");window.tnComposer.addQuote("乙","批","页");console.log(JSON.stringify(pdCompose(pdItems(),"")))''')
        self.assertEqual(got, "〔引用〕\n> 甲\n\n〔引用〕\n> [讲解页《页》]\n> 乙\n\n批")

    def test_composer_can_follows_textarea_state(self):
        got = self.run_js(r'''var a=window.tnComposer.can();document.body.appendChild(t);var b=window.tnComposer.can();t.readOnly=true;var d=window.tnComposer.can();
console.log(JSON.stringify([a,b,d]))''')
        self.assertEqual(got, [False, True, False])

    def test_pop_placeholder_can_be_overridden(self):
        got = self.run_js(r'''pdOpen({quote:"q",value:"",must:true,ph:"这里要怎么改…",anchor:{left:10,top:10,right:20,bottom:20},onOk:function(){}});
var a=inp().placeholder;pdOpen({quote:"q",value:"",must:true,anchor:{left:10,top:10,right:20,bottom:20},onOk:function(){}});console.log(JSON.stringify([a,inp().placeholder]))''')
        self.assertEqual(got, ["这里要怎么改…", "写批复，例如：做"])

    # ---- 合成消息 ----
    def test_compose_aw_lines_quotes_then_main_text_last(self):
        got = self.run_js(r'''var xs=[Object.assign({},A1),{kind:"quote",text:"一句话\n第二行",reply:"这里改成 X"},Object.assign({},A2),{kind:"quote",text:"只引用",reply:""}];
console.log(JSON.stringify(pdCompose(xs,"  主输入框的话  ")))''')
        self.assertEqual(got, "〔等你〕第1条「后台命令怎么做」：只做看输出末尾\n〔等你〕第2条「部署」：部\n\n"
                              "〔引用〕\n> 一句话\n> 第二行\n\n这里改成 X\n\n〔引用〕\n> 只引用\n\n主输入框的话")

    def test_compose_empty_main_and_no_items(self):
        got = self.run_js('console.log(JSON.stringify([pdCompose([A1],""),pdCompose([],"  原样  "),pdCompose([{kind:"quote",text:"a",reply:""}],"   ")]))')
        self.assertEqual(got, ["〔等你〕第1条「后台命令怎么做」：只做看输出末尾", "原样", "〔引用〕\n> a"])

    def test_empty_quote_line_keeps_quote_marker(self):
        got = self.run_js(r'console.log(JSON.stringify(pdCompose([{kind:"quote",text:"甲\n\n乙",reply:""}],"")))')
        self.assertEqual(got, "〔引用〕\n> 甲\n> \n> 乙")

    # ---- 任务小条（来源：右栏任务卡）----
    def test_compose_task_blocks_between_aw_and_main(self):
        got = self.run_js(r'''var xs=[{kind:"task",text:"高度比旧值换算",reply:""},Object.assign({},A2),{kind:"task",text:"提交并写回报",reply:"先别提交"}];
console.log(JSON.stringify(pdCompose(xs,"主")))''')
        self.assertEqual(got, "〔等你〕第2条「部署」：部\n\n〔任务〕高度比旧值换算\n\n〔任务〕提交并写回报\n\n先别提交\n\n主")

    def test_add_task_dedupes_same_title_and_survives_reload(self):
        got = self.run_js(r'''pdAddTask("甲");pdAddTask("甲");pdAddTask("乙");var n=pdItems().map(x=>[x.kind,x.text]);
pdMem={};console.log(JSON.stringify([n,pdItems().length,rows().length,pdCount()]))''')
        self.assertEqual(got, [[["task", "甲"], ["task", "乙"]], 2, 2, 2])

    def test_three_sources_show_distinct_icons_and_task_has_no_curly_quotes(self):
        got = self.run_js(r'''pdAddAw("m1","1",A1.head,A1.text,"做");pdAddQuote("引文","");pdAddTask("任务名");
console.log(JSON.stringify(rows().map(r=>[r.querySelector(".pdic").textContent,r.querySelector(".pdt").textContent])))''')
        self.assertEqual(got, [["等你", "“1. 后台命令怎么做？”"], ["会话", "“引文”"], ["任务", "任务名"]])

    def test_all_three_sources_use_lucide_paths_not_emoji(self):
        got = self.run_js(r'''pdAddAw("m1","1",A1.head,A1.text,"做");pdAddQuote("引文","");pdAddTask("任务名");
console.log(JSON.stringify(rows().map(r=>r.querySelector(".pdic").querySelector(".pdsv").innerHTML)))''')
        for piece in ("M5 22h14", "M5 2h14", "M17 22v-4.172", "M7 2v4.172"):  # hourglass：等你，四条 path 一条不少
            self.assertIn(piece, got[0])
        self.assertIn("M22 17a2 2 0 0 1-2 2H6.828", got[1])  # message-square：会话引用
        for piece in ("M13 5h8", "M13 12h8", "M13 19h8", "m3 17 2 2 4-4", 'x="3" y="4" width="6" height="6"'):  # list-todo：任务
            self.assertIn(piece, got[2])
        for svg in got:
            self.assertTrue(svg.startswith("<svg"))
        self.assertFalse([x for x in ("⏳", "◎") if x in pend.PEND_JS])  # 别退回 emoji：各端字形不一致

    def test_sent_task_removed_and_aw_state_message_has_no_prefix(self):
        got = self.run_js(r'''pdAddAw("m1","1",A1.head,A1.text,"做");pdAddTask("甲");pdSent(pdSendable());
console.log(JSON.stringify([pdItems().length,Object.values(awStates).map(x=>x.message)]))''')
        self.assertEqual(got, [0, ["第1条「后台命令怎么做」：做"]])  # 卡上「已发「…」」不带〔等你〕

    # ---- 增删改 ----
    def test_add_update_remove_and_one_aw_item_per_row(self):
        got = self.run_js(r'''pdAddAw("m1","1",A1.head,A1.text,"做");pdAddAw("m1","1",A1.head,A1.text,"不做");pdAddQuote("甲","");pdAddQuote("甲","");
var a=pdItems().map(x=>[x.kind,x.reply]);var id=pdItems()[1].id;pdUpdate(id,"改一下");var b=pdItems()[1].reply;pdRemove(id);
console.log(JSON.stringify([a,b,pdItems().length,pdFind("m1","1").reply,pdFind("m1","2")]))''')
        self.assertEqual(got, [[["aw", "不做"], ["quote", ""], ["quote", ""]], "改一下", 2, "不做", None])

    def test_changes_refresh_awbtn_rows_and_send_button_state(self):
        got = self.run_js('var r0=refreshCalls,y0=readyCalls;pdAddQuote("甲","");var a=[refreshCalls>r0,readyCalls>y0];r0=refreshCalls;pdRemove(pdItems()[0].id);console.log(JSON.stringify([a,refreshCalls>r0,pdCount()]))')
        self.assertEqual(got, [[True, True], True, 0])

    # ---- 按会话保存 ----
    def test_saved_per_pane_and_restored_after_reload(self):
        got = self.run_js(r'''pdAddQuote("甲","批复");P="b";var other=pdItems().length;pdAddQuote("乙","");var keys=Object.keys(_LS).sort();
pdMem={};P="a";var back=pdItems().map(x=>[x.text,x.reply]);P="b";var b2=pdItems().map(x=>x.text);
console.log(JSON.stringify([other,keys,back,b2]))''')
        self.assertEqual(got, [0, ["tn-pend-a", "tn-pend-b"], [["甲", "批复"]], ["乙"]])

    def test_emptied_pane_removes_storage_key(self):
        got = self.run_js('pdAddQuote("甲","");pdRemove(pdItems()[0].id);console.log(JSON.stringify(Object.keys(_LS)))')
        self.assertEqual(got, [])

    def test_broken_or_unavailable_storage_falls_back_to_memory(self):
        got = self.run_js(r'''_LS["tn-pend-a"]="{坏的";pdMem={};var a=pdItems().length;_LS["tn-pend-a"]=JSON.stringify([{id:"x"},{id:"y",kind:"quote",text:"好",reply:""}]);pdMem={};var b=pdItems().map(x=>x.id);
lsFail=true;pdMem={};pdAddQuote("内存里","");var c1=pdItems().length;console.log(JSON.stringify([a,b,c1]))''')
        self.assertEqual(got, [0, ["y"], 1])

    def test_restored_on_mount_renders_list(self):
        got = self.run_js(r'''_LS["tn-pend-a"]=JSON.stringify([{id:"q1",kind:"quote",text:"旧引用",reply:"旧批复"}]);pdMem={};mountAll();
console.log(JSON.stringify([rows().length,box().hidden]))''', mount=False)
        self.assertEqual(got, [1, False])

    # ---- 失效条目 ----
    def test_aw_item_goes_stale_when_card_is_replaced_but_is_kept(self):
        got = self.run_js(r'''latest={dataset:{id:"m1"}};pdAddAw("m1","1",A1.head,A1.text,"做");pdAddQuote("甲","");
var before=[pdItems().map(pdStale),pdCount()];latest={dataset:{id:"m2"}};hooks.forEach(fn=>fn({}));
console.log(JSON.stringify([before,pdItems().map(pdStale),pdCount(),pdItems().length,rows().map(r=>r.classList.contains("stale")),
pdCompose(pdSendable(),"")]))''')
        self.assertEqual(got, [[[False, False], 2], [True, False], 1, 2, [True, False], "〔引用〕\n> 甲"])

    def test_no_latest_bubble_means_not_stale(self):
        got = self.run_js('latest=null;pdAddAw("m1","1",A1.head,A1.text,"做");console.log(JSON.stringify(pdItems().map(pdStale)))')
        self.assertEqual(got, [False])

    # ---- 列表渲染 ----
    def test_row_escapes_text_shows_reply_tag_and_title(self):
        got = self.run_js(r'''pdAddQuote('<b>"引"</b> & \'单\'',"批 <i>复</i>");pdAddQuote("没批复","");var r=rows();
console.log(JSON.stringify([r.map(x=>x.querySelector(".pdt").textContent),r.map(x=>!!x.querySelector(".pdtag")),r[0].querySelector(".pdm").title,
r[0].querySelector(".pdtag").textContent]))''')
        self.assertEqual(got[0], ['“<b>"引"</b> & \'单\'”', "“没批复”"])
        self.assertEqual(got[1], [True, False])
        self.assertIn('批复：批 <i>复</i>', got[2])
        self.assertEqual(got[3], "有回复")

    def test_long_multiline_quote_is_collapsed_to_one_line_text(self):
        got = self.run_js(r'pdAddQuote("第一行\n\n  第二行","");console.log(JSON.stringify(rows()[0].querySelector(".pdt").textContent))')
        self.assertEqual(got, "“第一行 第二行”")

    def test_delete_button_removes_item_and_row(self):
        got = self.run_js('pdAddQuote("甲","");pdAddQuote("乙","");rows()[0].querySelector(".pdx").dispatchEvent({type:"click"});console.log(JSON.stringify([pdItems().map(x=>x.text),rows().length]))')
        self.assertEqual(got, [["乙"], 1])

    def test_list_hidden_when_empty_and_never_created_twice(self):
        got = self.run_js('var a=box().hidden;pdAddQuote("甲","");mountAll();mountAll();var n=f.parentNode.querySelectorAll(".pdlist").length;pdRemove(pdItems()[0].id);console.log(JSON.stringify([a,n,box().hidden]))')
        self.assertEqual(got, [True, 1, True])

    def test_list_sits_directly_above_input_form(self):
        got = self.run_js('var kids=f.parentNode.children;console.log(JSON.stringify(kids.indexOf(box())===kids.indexOf(f)-1))')
        self.assertTrue(got)

    def test_rerender_skipped_when_nothing_changed(self):
        got = self.run_js('pdAddQuote("甲","");var r0=rows()[0];hooks.forEach(fn=>fn({}));console.log(JSON.stringify(rows()[0]===r0))')
        self.assertTrue(got)

    # ---- 发出 ----
    def test_sent_removes_only_sent_items_and_marks_aw_rows_sent(self):
        got = self.run_js(r'''latest={dataset:{id:"m2"}};pdAddAw("m1","1",A1.head,A1.text,"做");pdAddAw("m2","1",A1.head,A1.text,"不做");pdAddQuote("甲","");
var sendable=pdSendable();pdSent(sendable);console.log(JSON.stringify([pdItems().map(x=>x.bid||x.text),Object.keys(awStates).length,Object.values(awStates).map(x=>[x.pending,x.message])]))''')
        self.assertEqual(got, [["m1"], 1, [[False, "第1条「后台命令怎么做」：不做"]]])

    def test_pdcount_counts_only_sendable(self):
        got = self.run_js('latest={dataset:{id:"m2"}};pdAddAw("m1","1",A1.head,A1.text,"做");console.log(JSON.stringify(pdCount()))')
        self.assertEqual(got, 0)

    # ---- 小输入框 ----
    def test_pop_shows_quote_preview_and_enter_confirms_with_reply(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"被引用的 <话>",value:"",anchor:{left:100,top:200,right:160,bottom:220},onOk:v=>out.push(v)});
var q=pop().querySelector(".pdq").textContent;inp().value="  做  ";var e=key(inp(),"Enter");
console.log(JSON.stringify([q,out,pop().hidden,e.defaultPrevented,document.activeElement===inp()]))''')
        self.assertEqual(got[:2], ["被引用的 <话>", ["做"]])
        self.assertTrue(got[2])
        self.assertTrue(got[3])

    def test_pop_confirm_button_and_blank_reply_allowed_for_quote(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"只引用",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:v=>out.push(v)});
var dis=ok().disabled;ok().dispatchEvent({type:"click"});console.log(JSON.stringify([dis,out,pop().hidden]))''')
        self.assertEqual(got, [False, [""], True])

    def test_pop_requires_reply_for_aw_items(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"1. 题",value:"",must:true,anchor:{left:1,top:1,right:2,bottom:2},onOk:v=>out.push(v)});
var d0=ok().disabled;key(inp(),"Enter");var shown=!pop().hidden;inp().value="做";inp().dispatchEvent({type:"input"});var d1=ok().disabled;
ok().dispatchEvent({type:"click"});console.log(JSON.stringify([d0,shown,d1,out]))''')
        self.assertEqual(got, [True, True, False, ["做"]])

    def test_pop_escape_and_outside_click_cancel_without_adding(self):
        got = self.run_js(r'''var out=[];function open(){pdOpen({quote:"q",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:v=>out.push(v)})}
open();var e=key(inp(),"Escape");var a=pop().hidden;open();inp().value="x";document.dispatchEvent({type:"pointerdown",target:new El()});var b=pop().hidden;
open();document.dispatchEvent({type:"pointerdown",target:inp()});var c1=pop().hidden;
open();var tw=window.tnEsc({preventDefault(){},stopImmediatePropagation(){}});var d=pop().hidden;var tw2=window.tnEsc?window.tnEsc({}):0;
console.log(JSON.stringify([a,b,c1,d,tw,out,e.defaultPrevented]))''')
        self.assertEqual(got, [True, True, False, True, True, [], True])

    def test_pop_ime_enter_does_not_confirm(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"q",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:v=>out.push(v)});inp().value="zuo";
key(inp(),"Enter",{isComposing:true});key(inp(),"Enter",{keyCode:229});key(inp(),"Enter",{shiftKey:true});console.log(JSON.stringify([out,pop().hidden]))''')
        self.assertEqual(got, [[], False])

    def test_pop_prefills_value_for_editing_and_reopen_replaces_old(self):
        got = self.run_js(r'''pdOpen({quote:"a",value:"旧批复",anchor:{left:1,top:1,right:2,bottom:2},onOk:()=>{}});var v=inp().value;
pdOpen({quote:"b",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:()=>{}});console.log(JSON.stringify([v,inp().value,document.body.querySelectorAll(".pdpop").length,pop().querySelector(".pdq").textContent]))''')
        self.assertEqual(got, ["旧批复", "", 1, "b"])

    def test_pop_desktop_floats_below_anchor_or_above_when_no_room(self):
        got = self.run_js(r'''pdOpen({quote:"a",value:"",anchor:{left:100,top:200,right:160,bottom:220},onOk:()=>{}});var a=[parseFloat(pop().style.left),parseFloat(pop().style.top)];
pdOpen({quote:"a",value:"",anchor:{left:100,top:760,right:160,bottom:780},onOk:()=>{}});var b=parseFloat(pop().style.top);console.log(JSON.stringify([a,b]))''')
        self.assertGreater(got[0][1], 220)
        self.assertEqual(got[0][0], 100)
        self.assertLess(got[1] + 90, 760)

    def test_pop_stays_inside_visual_viewport_on_phone_with_keyboard(self):
        got = self.run_js(r'''window.innerWidth=390;window.innerHeight=844;window.visualViewport=Object.assign(new El(),{offsetLeft:0,offsetTop:40,width:390,height:380});
pdOpen({quote:"a",value:"",anchor:{left:300,top:100,right:380,bottom:120},onOk:()=>{}});var p=pop();
var x=parseFloat(p.style.left),y=parseFloat(p.style.top),w=p.offsetWidth,h=p.offsetHeight;
window.visualViewport.height=300;window.visualViewport.dispatchEvent({type:"resize"});var y2=parseFloat(p.style.top);
console.log(JSON.stringify([x,y,w,h,y2]))''')
        x, y, w, h, y2 = got
        self.assertGreaterEqual(x, 8)
        self.assertLessEqual(x + w, 390 - 8 + 0.01)
        self.assertGreaterEqual(y, 40)
        self.assertLessEqual(y + h, 40 + 380)
        self.assertLessEqual(y2 + h, 40 + 300)

    def test_row_click_opens_edit_pop_and_saves_reply(self):
        got = self.run_js(r'''pdAddQuote("甲","旧");rows()[0].querySelector(".pdm").dispatchEvent({type:"click"});var v=inp().value;inp().value="新";key(inp(),"Enter");
console.log(JSON.stringify([v,pdItems()[0].reply,rows()[0].querySelector(".pdtag")?1:0]))''')
        self.assertEqual(got, ["旧", "新", 1])

    def test_confirm_moves_focus_back_on_desktop_but_blurs_on_touch(self):
        got = self.run_js(r'''var n0=focusLog.length;pdOpen({quote:"q",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:()=>{}});key(inp(),"Enter");var a=focusLog[focusLog.length-1]===t;
coarse=true;pdOpen({quote:"q",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:()=>{}});key(inp(),"Enter");console.log(JSON.stringify([a,document.activeElement===null]))''')
        self.assertEqual(got, [True, True])

    # ---- 静态约束 ----
    def test_css_four_rows_then_scroll_and_touch_targets(self):
        css = pend.PEND_CSS
        self.assertRegex(css, r"\.pdlist\{[^}]*overflow-y:auto")
        self.assertRegex(css, r"\.pdlist\{[^}]*max-height:[^;}]*4")
        self.assertIn("pointer:coarse", css)
        self.assertNotIn("animation", css)
        self.assertNotIn("#", re.sub(r"/\*.*?\*/", "", css))  # 不硬编码颜色

    def test_wired_once_into_session_page(self):
        self.assertEqual(ui.JS.count(pend.PEND_JS), 1)
        self.assertIn(pend.PEND_CSS.split("}")[0], ui.CSS)

    def test_whole_page_script_passes_node_check(self):
        scripts = re.findall(r"<script>(.*?)</script>", ui.JS, re.S)
        self.assertTrue(scripts)
        with tempfile.TemporaryDirectory() as d:
            for i, s in enumerate(scripts):
                p = Path(d) / f"s{i}.js"
                p.write_text(s, encoding="utf-8")
                r = subprocess.run([NODE, "--check", str(p)], capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stderr[:600])


if __name__ == "__main__":
    unittest.main()
