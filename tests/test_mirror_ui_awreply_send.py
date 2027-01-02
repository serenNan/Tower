"""「在等你」回复浮层：回车直接发送、Shift+回车加入待发列表（引用条）、中文输入法不误发；批注/引用照旧只进待发列表。
用 node 跑真实的 PEND_JS（含 POP_JS 与待发列表），假 DOM、假发送链路，不访问真实会话。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_bubbles as bubbles  # noqa: E402
import tower_app.features.web.chat.mirror_ui_awbtn as awbtn  # noqa: E402
import tower_app.features.web.chat.mirror_ui_chat as chat  # noqa: E402
import tower_app.features.web.chat.mirror_ui_pending as pend  # noqa: E402
import tower_plugins.docs.mirror_ui_docpane as dp  # noqa: E402

NODE = shutil.which("node")

def real_submit_handler():
    """从会话页真源码里抠出提交处理那一段：测试跑的就是线上那条投递链路，不是另写的假货。"""
    m = re.search(r'f\.addEventListener\("submit",function\(e\)\{.*?grow\(\);.*?historyEditFinish\(false\)\}\);', chat.EXT_JS, re.S)
    assert m, "提交处理没找到；记得同步更新这条测试"
    return m.group(0)


SETUP = r'''
class El{constructor(tag){this.tagName=(tag||"div").toUpperCase();this.className="";this.children=[];this.parentNode=null;this.dataset={};this.style={};this.hidden=false;this.value="";this.ev={};this._attr={};this.disabled=false;this._text="";this.title="";this.readOnly=false}
 get classList(){const x=this;return{contains:k=>x.className.split(" ").includes(k),add:k=>{if(!x.classList.contains(k))x.className=(x.className+" "+k).trim()},remove:k=>{x.className=x.className.split(" ").filter(a=>a&&a!==k).join(" ")},toggle:(k,on)=>on?x.classList.add(k):x.classList.remove(k)}}
 get firstChild(){return this.children[0]||null}
 get childNodes(){return this.children}
 get lastChild(){return this.children[this.children.length-1]||null}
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
 closest(q){let x=this;while(x&&!x.matches(q))x=x.parentNode;return x||null}
 setAttribute(k,v){this._attr[k]=String(v)} getAttribute(k){return k in this._attr?this._attr[k]:null}
 removeAttribute(k){delete this._attr[k]}
 addEventListener(k,fn){(this.ev[k]=this.ev[k]||[]).push(fn)}
 dispatchEvent(e){e.target=e.target||this;e.defaultPrevented=false;e.preventDefault=()=>{e.defaultPrevented=true};e.stopPropagation=e.stopImmediatePropagation=()=>{e.stopped=true};
  (this.ev[e.type]||[]).forEach(f=>f(e));return e}
 focus(){document.activeElement=this;focusLog.push(this)} blur(){if(document.activeElement===this)document.activeElement=null}
 setSelectionRange(){} getBoundingClientRect(){return{left:10,top:300,right:110,bottom:320,width:100,height:20}}
 get offsetWidth(){return parseFloat(this.style.width)||300} get offsetHeight(){return 90}
}
var focusLog=[],document=new El("html");document.body=new El("body");document.createElement=t=>new El(t);document.activeElement=null;
var window=Object.assign(new El(),{innerWidth:1200,innerHeight:900}),navigator={},readyCalls=0,refreshCalls=0,hooks=[],mounts=[],P="a",say={textContent:""};
var _LS={},localStorage={getItem:k=>k in _LS?_LS[k]:null,setItem:(k,v)=>{_LS[k]=String(v)},removeItem:k=>{delete _LS[k]}};
var coarse=false;function matchMedia(){return{matches:coarse}}
var c=new El(),f=new El("form"),t=new El("textarea");document.body.appendChild(c);document.body.appendChild(f);f.dataset.tok="x";
function ready(){readyCalls++}function awRefresh(){refreshCalls++}function gap(){return 0}function down(){}
var awStates=Object.create(null),latest=null;function awLatest(){return latest}
function setTimeout(){return 1}function clearTimeout(){}
function Event(type){this.type=type}
function pop(){return document.body.querySelector(".pdpop")}
function inp(){return pop().querySelector(".pdin")}
function ok(){return pop().querySelector(".pdok")}
function tip(){return pop().querySelector(".pdtip")}
function key(el,k,x){return el.dispatchEvent(Object.assign({type:"keydown",key:k},x||{}))}
function mountAll(){mounts.forEach(fn=>fn())}
function pdRows(){var b=f.parentNode.querySelector(".pdlist");return b?b.querySelectorAll(".pdi"):[]}
var atts=[],sentTexts=[],protect=true,cardsSeen=[],taken=[];
function sendText(v,it){sentTexts.push(v);if(!protect){say.textContent="这条没发出去，可能要接一下";return {scProtected:false}}return {scProtected:true}}
function take(){var it=atts;atts=[];taken.push(it);cards();return it}
function cards(){cardsSeen.push(atts.length)}
function dk(){return "draft:a"}function scWarn(){}function scTopic(){return null}function grow(){}function scFeed(){}
var note=say;
f.requestSubmit=function(){f.dispatchEvent({type:"submit",target:f})}
var AWS={quote:"1. 后台命令怎么做？",bid:"m1",n:"1",head:"第1条「后台命令怎么做」：",text:"1. 后台命令怎么做？"};
function openAw(){pdOpen({quote:AWS.quote,value:"",must:true,aw:{bid:AWS.bid,n:AWS.n,head:AWS.head,text:AWS.text},anchor:{left:10,top:300,right:110,bottom:320},onOk:function(v){pdAddAw(AWS.bid,AWS.n,AWS.head,AWS.text,v)}})}
'''


@unittest.skipUnless(NODE, "需要 node")
class AwReplySendTest(unittest.TestCase):
    def run_js(self, body):
        src = SETUP + pend.PEND_JS + "\n" + real_submit_handler() + "\nmountAll();\n" + \
              "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    # ---- 在等你：回车直接发送 ----
    def test_enter_sends_the_reply_without_touching_the_pending_list_first(self):
        got = self.run_js(r'''openAw();inp().value="  按 B  ";key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,pop().hidden,pdItems().length,JSON.stringify(awStates)]))''')
        self.assertEqual(got[0], ["〔等你〕第1条「后台命令怎么做」：按 B"])
        self.assertTrue(got[1])
        self.assertEqual(got[2], 0)  # 直接发出去了，列表里不留一条「已选」

    def test_enter_send_button_is_labelled_send(self):
        got = self.run_js('openAw();console.log(JSON.stringify([ok().getAttribute("aria-label"),inp().placeholder]))')
        self.assertEqual(got[0], "发送")
        self.assertIn("回车直接发送", got[1])
        self.assertIn("Shift+回车加入待发", got[1])  # 两种键各自干什么得写在框里，别只说发送

    def test_enter_keeps_the_unsent_composer_draft_and_attachments(self):
        got = self.run_js(r'''t.value="没写完的草稿";atts.push({f:{name:"a.pdf"}});cardsSeen=[];openAw();inp().value="做";key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,t.value,atts.length,JSON.stringify(taken),cardsSeen.slice(-1)[0]]))''')
        self.assertEqual(got[0], ["〔等你〕第1条「后台命令怎么做」：做"])
        self.assertEqual(got[1:4], ["没写完的草稿", 1, "[[]]"])  # 附件没当这次的内容发出去
        self.assertEqual(got[4], 1)  # 最后一次重画看到附件还在：不发完就悄悄失踪

    def test_enter_sends_only_this_reply_and_keeps_the_other_pending_items(self):
        got = self.run_js(r'''pdAddQuote("别的引用","别的批复");openAw();inp().value="做";key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,JSON.stringify(pdItems().map(x=>[x.kind,x.text,x.reply]))]))''')
        self.assertEqual(got[0], ["〔等你〕第1条「后台命令怎么做」：做"])
        self.assertEqual(got[1], '[["quote","别的引用","别的批复"]]')

    def test_enter_with_blank_reply_does_nothing(self):
        got = self.run_js(r'''openAw();inp().value="   ";key(inp(),"Enter");console.log(JSON.stringify([sentTexts,pop().hidden,pdItems().length]))''')
        self.assertEqual(got, [[], False, 0])

    def test_enter_while_sending_is_blocked_keeps_the_pop_open_with_reason(self):
        got = self.run_js(r'''f.dataset.canSend="0";f.dataset.sendReason="会话正在收尾，暂时不能发送";openAw();inp().value="做";key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,pop().hidden,pdItems().length,tip()&&tip().textContent]))''')
        self.assertEqual(got[:3], [[], False, 0])
        self.assertIn("不能发送", got[3] or "")

    def test_flight_protection_refusal_keeps_the_reply_and_leaves_no_stray_row(self):
        got = self.run_js(r'''protect=false;openAw();inp().value="做";key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,pop().hidden,inp().value,pdItems().length,t.value,tip()&&tip().textContent]))''')
        self.assertEqual(got[0], ["〔等你〕第1条「后台命令怎么做」：做"])
        self.assertFalse(got[1])  # 浮层留着，批复不用重敲
        self.assertEqual(got[2], "做")
        self.assertEqual(got[3], 0)  # 临时条目撤干净，不留一条等在那里被下次误发
        self.assertEqual(got[4], "")
        self.assertIn("再按回车", got[5] or "")

    def test_retry_after_a_refusal_sends_once(self):
        got = self.run_js(r'''protect=false;openAw();inp().value="做";key(inp(),"Enter");protect=true;key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,pop().hidden,pdItems().length]))''')
        self.assertEqual(got, [["〔等你〕第1条「后台命令怎么做」：做", "〔等你〕第1条「后台命令怎么做」：做"], True, 0])

    # ---- 中文输入法组字态：选词回车绝不发送、也不进输入框 ----
    def test_ime_composition_enter_never_sends_or_fills(self):
        got = self.run_js(r'''openAw();inp().value="zuo";key(inp(),"Enter",{isComposing:true});key(inp(),"Enter",{keyCode:229});
key(inp(),"Enter",{isComposing:true,shiftKey:true});console.log(JSON.stringify([sentTexts,pop().hidden,t.value,pdItems().length]))''')
        self.assertEqual(got, [[], False, "", 0])

    # ---- Shift+回车：不发送，加入待发列表（引用条，发时带「第几条」）----
    def test_shift_enter_adds_to_pending_instead_of_sending(self):
        got = self.run_js(r'''openAw();inp().value="  还要补充  ";var e=key(inp(),"Enter",{shiftKey:true});
console.log(JSON.stringify([sentTexts,pop().hidden,t.value,e.defaultPrevented,pdItems().map(x=>[x.kind,x.n,x.reply])]))''')
        self.assertEqual(got[0], [])  # 不直发
        self.assertTrue(got[1])
        self.assertEqual(got[2], "")  # 不再往输入框塞纯文本
        self.assertTrue(got[3])
        self.assertEqual(got[4], [["aw", "1", "还要补充"]])  # 加进待发，仍带「第几条」

    def test_shift_enter_keeps_the_awaiting_attribution_when_sent_later(self):
        got = self.run_js(r'''openAw();inp().value="按 B";key(inp(),"Enter",{shiftKey:true});f.requestSubmit();
console.log(JSON.stringify(sentTexts))''')
        self.assertEqual(got, ["〔等你〕第1条「后台命令怎么做」：按 B"])

    def test_shift_enter_still_queues_when_send_is_blocked(self):
        got = self.run_js(r'''f.dataset.canSend="0";f.dataset.sendReason="会话正在跑";openAw();inp().value="按 B";key(inp(),"Enter",{shiftKey:true});
console.log(JSON.stringify([sentTexts,pdItems().map(x=>x.reply),t.value]))''')
        self.assertEqual(got[0], [])  # 被拦也不直发
        self.assertEqual(got[1], ["按 B"])  # 只是排队，跟能不能发无关
        self.assertEqual(got[2], "")

    def test_shift_enter_keeps_the_composer_draft_untouched(self):
        got = self.run_js(r'''t.value="输入框原有草稿";openAw();inp().value="按 B";key(inp(),"Enter",{shiftKey:true});console.log(JSON.stringify([t.value,pdItems().length]))''')
        self.assertEqual(got, ["输入框原有草稿", 1])

    def test_shift_enter_row_shows_the_question_it_answers(self):
        got = self.run_js(r'''openAw();inp().value="按 B";key(inp(),"Enter",{shiftKey:true});var r=pdRows()[0];
console.log(JSON.stringify([r.querySelector(".pdic").textContent,r.querySelector(".pdt").textContent,r.querySelector(".pdtag").textContent,r.querySelector(".pdm").title.slice(0,20)]))''')
        self.assertEqual(got[0], "等你")  # 挂在输入框上方的待发条，不是一段无主文字
        self.assertIn("1. 后台命令怎么做？", got[1])
        self.assertEqual(got[2], "有回复")
        self.assertIn("批复：按 B", got[3])

    def test_shift_enter_twice_updates_the_same_pending_row(self):
        got = self.run_js(r'''openAw();inp().value="按 B";key(inp(),"Enter",{shiftKey:true});
openAw();inp().value="按 A";key(inp(),"Enter",{shiftKey:true});
console.log(JSON.stringify([pdItems().map(x=>x.reply),sentTexts]))''')
        self.assertEqual(got, [["按 A"], []])  # 同一条在等你的批复更新，不叠两条

    # ---- 批注 / 引用：行为不变，回车只是加入待发列表 ----
    def test_annotation_pop_still_adds_to_pending_list(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"原文一句",value:"",must:true,ph:"这里要怎么改…",anchor:{left:1,top:1,right:2,bottom:2},onOk:function(v){out.push(v);pdAddQuote("原文一句",v)}});
var label=ok().getAttribute("aria-label");inp().value="改成 X";key(inp(),"Enter");
console.log(JSON.stringify([label,out,sentTexts,pdItems().length,tip()]))''')
        self.assertEqual(got[:4], ["加入待发", ["改成 X"], [], 1])
        self.assertIsNone(got[4])  # 没有「回车发送」提示条

    def test_quote_pop_still_adds_to_pending_list(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"选中的话",value:"",anchor:{left:1,top:1,right:2,bottom:2},onOk:function(v){out.push(v);pdAddQuote("选中的话",v)}});
inp().value="补充";key(inp(),"Enter");console.log(JSON.stringify([ok().getAttribute("aria-label"),out,sentTexts,pdItems().length]))''')
        self.assertEqual(got, ["加入待发", ["补充"], [], 1])

    def test_shift_enter_on_annotation_pop_keeps_the_old_confirm(self):
        got = self.run_js(r'''var out=[];pdOpen({quote:"原文一句",value:"",must:true,anchor:{left:1,top:1,right:2,bottom:2},onOk:v=>out.push(v)});
inp().value="改成 X";var e=key(inp(),"Enter",{shiftKey:true});console.log(JSON.stringify([out,pop().hidden,t.value,e.defaultPrevented]))''')
        self.assertEqual(got[:3], [[], False, ""])
        self.assertFalse(got[3])  # 单行输入框不换行，Shift+回车不改变批注行为


@unittest.skipUnless(NODE, "需要 node")
class AwReplyWiringTest(unittest.TestCase):
    """真实 awbtn 渲染 + 真实浮层：点「回复…」带出在等你上下文，回车即发。"""

    def run_js(self, body):
        src = SETUP + awbtn.AWBTN_JS + pend.PEND_JS + "\n" + real_submit_handler() + r'''
function card(id,text){var b=new El("div");b.className="b ai";b.dataset.id=id;var a=new El("div");a.className="aw";var ol=new El("ol");ol.className="awaiting-items";
[].concat(text).forEach(x=>{var li=new El("li"),tx=new El("#text");tx.textContent=x;li.appendChild(tx);ol.appendChild(li)});a.appendChild(ol);b.appendChild(a);c.appendChild(b);return b}
function plain(id){var b=new El("div");b.className="b ai";b.dataset.id=id;b.textContent="正在跑测试";c.appendChild(b);return b}
function btn(b,txt,i){return b.querySelectorAll("button").filter(x=>x.textContent===txt)[i||0]}
function poll(){hooks.forEach(fn=>fn({}))}
function open2(b,i){btn(b,"回复…",i).onclick({preventDefault(){}})}
function quote(){return pop().querySelector(".pdq").textContent}
function tags(){return pdRows().map(r=>{var x=r.querySelector(".pdtag");return x?x.textContent:""})}
var A="你拍 日报格式：按旧版（建议）/换新版",B="你拍 乱码修法：自动转英文（建议）/只加醒目提示";
mountAll();
''' + "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_reply_button_shift_enter_queues_with_the_real_on_ok(self):
        got = self.run_js(r'''var b=card("m1","1. 后台命令怎么做：只做看输出末尾，还是都不做");awRefresh();
btn(b,"回复…").onclick({preventDefault(){}});inp().value="两种都不做";key(inp(),"Enter",{shiftKey:true});
console.log(JSON.stringify([sentTexts,pdItems().map(x=>[x.kind,x.n,x.head,x.reply]),t.value]))''')
        self.assertEqual(got[0], [])  # 不直发
        self.assertEqual(got[1], [["aw", "1", "第1条「后台命令怎么做」：", "两种都不做"]])  # 归属来自真 onOk
        self.assertEqual(got[2], "")

    def test_reply_button_carries_aw_context_so_enter_sends(self):
        got = self.run_js(r'''var b=card("m1","1. 后台命令怎么做：只做看输出末尾，还是都不做");awRefresh();
btn(b,"回复…").onclick({preventDefault(){}});inp().value="两种都不做";key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,pop().hidden,b.textContent.includes("已发「第1条")]))''')
        self.assertEqual(got[0], ["〔等你〕第1条「后台命令怎么做」：两种都不做"])
        self.assertTrue(got[1])
        self.assertTrue(got[2])


@unittest.skipUnless(NODE, "需要 node")
class AwFollowTest(unittest.TestCase):
    """正在写回复时会话又回了话、清单换了编号：回车照样发得出去，编号跟着换成新的。"""

    run_js = AwReplyWiringTest.run_js

    OPEN = r'''var m1=card("m1",["1. "+A,"2. "+B]);poll();open2(m1,1);inp().value="转英文之后提示可以吗";'''

    def test_item_moved_to_another_number(self):
        got = self.run_js(self.OPEN + r'''var m2=card("m2",["1. "+B]);poll();var q=quote();key(inp(),"Enter");
console.log(JSON.stringify([sentTexts,pop().hidden,q,m2.textContent.includes("已发「第1条"),pdItems().length]))''')
        self.assertEqual(got[0], ["〔等你〕第1条「你拍 乱码修法」：转英文之后提示可以吗"])
        self.assertTrue(got[1])
        self.assertTrue(got[2].startswith("1. 你拍 乱码修法"))  # 浮层里引用的那行，编号也换成新的
        self.assertEqual(got[3:], [True, 0])  # 新清单上这条标成已发

    def test_item_no_longer_listed_is_sent_and_says_which_list(self):
        """新清单里没有这条了：照发，题头写明是上一份清单的，别让会话按新编号理解。只是题干像的不算同一件。"""
        for new in ('"2. "+A', '"1. 你拍 乱码修法：全部重写/先不动"', '"无"'):
            got = self.run_js(self.OPEN + 'card("m2",[' + new + ']);poll();var q=quote();key(inp(),"Enter");'
                              'console.log(JSON.stringify([sentTexts,pop().hidden,q]))')
            self.assertEqual(got[0], ["〔等你〕第2条「你拍 乱码修法（上一份清单）」：转英文之后提示可以吗"], new)
            self.assertTrue(got[1])
            self.assertTrue(got[2].startswith("（上一份清单）2. 你拍 乱码修法"), got[2])

    def test_progress_message_without_a_list_keeps_the_number(self):
        got = self.run_js(self.OPEN + r'''plain("m2");poll();var q=quote();key(inp(),"Enter");console.log(JSON.stringify([sentTexts,pop().hidden,q]))''')
        self.assertEqual(got[:2], [["〔等你〕第2条「你拍 乱码修法」：转英文之后提示可以吗"], True])
        self.assertTrue(got[2].startswith("2. 你拍 乱码修法"))

    def test_new_list_then_progress_uses_the_new_number(self):
        got = self.run_js(self.OPEN + r'''card("m2",["1. "+B,"2. "+A]);plain("m3");poll();key(inp(),"Enter");console.log(JSON.stringify(sentTexts))''')
        self.assertEqual(got, ["〔等你〕第1条「你拍 乱码修法」：转英文之后提示可以吗"])

    def test_card_still_parked_in_the_todo_panel_counts_as_that_reply(self):
        """最新那张卡平时被搬进待办卡片：新回复刚到、还没搬回去的那一瞬也得认得出是哪条回复的。"""
        got = self.run_js(r'''var host=new El("div");document.getElementById=id=>id==="tpa"?host:null;c.appendChild(host);''' + self.OPEN.replace(
            "poll();", "var k=m1.firstChild;k.tpHome=m1;host.appendChild(k);poll();", 1).replace("open2(m1,1)", "open2(host,1)")
            + r'''plain("m2");poll();key(inp(),"Enter");console.log(JSON.stringify(sentTexts))''')
        self.assertEqual(got, ["〔等你〕第2条「你拍 乱码修法」：转英文之后提示可以吗"])

    def test_blocked_then_list_changed_then_retry(self):
        got = self.run_js(self.OPEN + r'''f.dataset.canSend="0";key(inp(),"Enter");var kept=[pop().hidden,inp().value];card("m2",["1. "+B]);poll();
f.dataset.canSend="1";key(inp(),"Enter");console.log(JSON.stringify([kept,sentTexts,pop().hidden]))''')
        self.assertEqual(got, [[False, "转英文之后提示可以吗"], ["〔等你〕第1条「你拍 乱码修法」：转英文之后提示可以吗"], True])

    def test_shift_enter_after_the_change_queues_a_row_that_really_sends(self):
        got = self.run_js(self.OPEN + r'''card("m2",["1. "+B]);poll();key(inp(),"Enter",{shiftKey:true});var t0=tags();f.requestSubmit();
console.log(JSON.stringify([t0,sentTexts,pdItems().length]))''')
        self.assertEqual(got, [["有回复"], ["〔等你〕第1条「你拍 乱码修法」：转英文之后提示可以吗"], 0])

    def test_queued_rows_follow_the_new_list(self):
        """已经加进待发的：同一句还在新清单里就跟过去，不在了才标已失效、不随发送。"""
        got = self.run_js(r'''var m1=card("m1",["1. "+A,"2. "+B]);poll();
open2(m1,0);inp().value="旧版";key(inp(),"Enter",{shiftKey:true});open2(m1,0);inp().value="转英文";key(inp(),"Enter",{shiftKey:true});
plain("m2");poll();var mid=tags();var m3=card("m3",["1. "+B]);poll();var after=tags(),picked=m3.textContent.includes("已选「转英文」");f.requestSubmit();
console.log(JSON.stringify([mid,after,picked,sentTexts,pdItems().map(x=>x.reply)]))''')
        self.assertEqual(got[0], ["有回复", "有回复"])  # 中间只是报进度：清单没换，两条都还有效
        self.assertEqual(got[1], ["已失效", "有回复"])
        self.assertEqual(got[2:], [True, ["〔等你〕第1条「你拍 乱码修法」：转英文"], ["旧版"]])

    def test_queued_row_shows_the_new_number(self):
        """待发小条上显示的编号也跟着换，别发的是第 1 条、看着还是第 2 条。"""
        got = self.run_js(self.OPEN + r'''key(inp(),"Enter",{shiftKey:true});var see=()=>pdRows()[0].querySelector(".pdt").textContent,t0=see();
card("m2",["1. "+B]);poll();console.log(JSON.stringify([t0,see()]))''')
        self.assertEqual([x[:12] for x in got], ["“2. 你拍 乱码修法：", "“1. 你拍 乱码修法："])

    def test_queued_row_never_replaces_a_newer_choice(self):
        got = self.run_js(r'''card("m1",["1. "+A,"2. "+B]);pdAddAw("m1","2","第2条「你拍 乱码修法」：","2. "+B,"旧的");pdAddAw("m2","1","第1条「你拍 乱码修法」：","1. "+B,"新的");
card("m2",["1. "+B]);poll();console.log(JSON.stringify(pdItems().map(x=>[x.bid,x.reply])))''')
        self.assertEqual(got, [["m1", "旧的"], ["m2", "新的"]])

    def test_a_dropped_queued_row_never_comes_back(self):
        """失效过的批复不复活：以后清单里又出现同样一句，可能已经是另一件事，不能带着旧批复自己发出去。"""
        dropped = self.OPEN + r'''key(inp(),"Enter",{shiftKey:true});card("m2",["1. "+A]);poll();'''
        chosen = r'''card("m1",["1. "+A,"2. "+B]);pdAddAw("m1","2","第2条「你拍 乱码修法」：","2. "+B,"旧的");card("m2",["1. "+B]);pdAddAw("m2","1","第1条「你拍 乱码修法」：","1. "+B,"新的");poll();f.requestSubmit();sentTexts.length=0;'''
        before = r'''pdItems().push({id:"old1",kind:"aw",bid:"m0",n:"1",head:"第1条「你拍 乱码修法」：",text:"1. "+B,reply:"旧的"});'''  # 上线前就留在浏览器里的失效条目
        for start in (dropped, chosen, before):
            got = self.run_js(start + r'''card("m3",["1. "+B]);poll();plain("m4");poll();var t0=tags();t.value="别的事";f.requestSubmit();
console.log(JSON.stringify([t0,sentTexts,pdItems().length]))''')
            self.assertEqual(got, [["已失效"], ["别的事"], 1], start)

    def test_list_closed_with_nothing_left_drops_queued_rows(self):
        """会话写「AWAITING: 无」或只剩在等别人的事：清单了结了，存着的旧批复不能再跟着下一句话发出去。页面标记取自真实渲染。"""
        for text in ("AWAITING: 无", "AWAITING: 无。", "AWAITING:\n无", "AWAITING:\n1. 等部署台回报"):
            html = bubbles._bubble("ai", "", "弄好了。\n\n" + text)[1]
            self.assertIn(' data-awend="1"', html.split(">")[0], text)
            self.assertNotIn("awend", html.split(">", 1)[1], text)  # 正文里不留东西，免得撑出空隙
            end = 'plain("m2").dataset.awend="1";poll();'
            got = self.run_js(self.OPEN + r'''key(inp(),"Enter",{shiftKey:true});''' + end + r'''var t0=tags();t.value="别的事";f.requestSubmit();console.log(JSON.stringify([t0,sentTexts]))''')
            self.assertEqual(got, [["已失效"], ["别的事"]], text)
            got = self.run_js(self.OPEN + end + r'''key(inp(),"Enter");console.log(JSON.stringify(sentTexts))''')
            self.assertEqual(got, ["〔等你〕第2条「你拍 乱码修法（上一份清单）」：转英文之后提示可以吗"], text)
        for text in ("AWAITING:", "AWAITING: 1. 你拍 颜色：红/蓝", "只是说说", "> 上一条\n> AWAITING: 无"):
            self.assertNotIn("awend", bubbles._bubble("ai", "", text)[1], text)
        self.assertNotIn("awend", bubbles._bubble("peer", "甲", "弄好了。\n\nAWAITING: 无")[1])
        self.assertNotIn("awend", bubbles._bubble("me", "", "弄好了。\n\nAWAITING: 无")[1])

    def test_old_cached_page_shown_first_never_drops_a_queued_row(self):
        """切回会话时先画的是缓存的旧页（还没有出题那条回复）：不能拿它判失效，追上新内容后照常跟清单。"""
        got = self.run_js(r'''card("m2",["1. "+A,"2. "+B]);pdAddAw("m2","2","第2条「你拍 乱码修法」：","2. "+B,"转英文");c.children.length=0;
card("m1",["1. "+A]);poll();var t0=tags();c.children.length=0;card("m1",["1. "+A]);card("m2",["1. "+A,"2. "+B]);poll();var t1=tags();card("m3",["1. "+B]);poll();
f.requestSubmit();console.log(JSON.stringify([t0,t1,sentTexts]))''')
        self.assertEqual(got, [["已失效"], ["有回复"], ["〔等你〕第1条「你拍 乱码修法」：转英文"]])

    def test_list_cut_off_in_a_long_reply_counts_as_changed(self):
        """回复太长，末尾的清单被截掉、页面上看不见：当作清单变了，不能当成只是报进度。"""
        long = "一段说明。\n\n" * 900
        for tail in ("AWAITING: 无", "AWAITING:\n1. 你拍 颜色：红/蓝"):
            self.assertIn(' data-awend="1"', bubbles._bubble("ai", "", long + tail)[1].split(">")[0], tail)
        self.assertIn(' data-awend="1"', bubbles._bubble("ai", "", "字" * (bubbles.CUT - 5) + "\nAWAITING: 无")[1])  # 词正好跨在截断点上
        self.assertNotIn("awend", bubbles._bubble("ai", "", long)[1])

    def test_a_list_in_between_that_left_it_out_counts(self):
        """几条回复一起到、或往上翻才把出题那条加载出来：中间有一份清单已经没有这件了，后来又出现同一句也不算同一件。"""
        for start in ("poll();", "c.children.length=0;card('m2',['1. '+A]);card('m3',['1. '+B]);poll();c.children.length=0;card('m1',['1. '+A,'2. '+B]);"):
            tail = r'''card("m2",["1. "+A]);card("m3",["1. "+B]);poll();var t0=tags();t.value="别的事";f.requestSubmit();console.log(JSON.stringify([t0,sentTexts]))'''
            got = self.run_js(r'''card("m1",["1. "+A,"2. "+B]);pdAddAw("m1","2","第2条「你拍 乱码修法」：","2. "+B,"转英文");''' + start + tail)
            self.assertEqual(got, [["已失效"], ["别的事"]], start)

    def test_reply_to_a_vanished_item_never_replaces_another_queued_row(self):
        got = self.run_js(self.OPEN + r'''key(inp(),"Enter",{shiftKey:true});open2(m1,0);inp().value="按旧版";card("m2",["1. "+B]);poll();plain("m3");poll();
key(inp(),"Enter");console.log(JSON.stringify([sentTexts,pdItems().map(x=>x.reply),tags()]))''')
        self.assertEqual(got, [["〔等你〕第1条「你拍 日报格式（上一份清单）」：按旧版"], ["转英文之后提示可以吗"], ["有回复"]])

    def test_same_sentence_twice_keeps_its_own_number(self):
        got = self.run_js(self.OPEN.replace('"1. "+A', '"1. "+B') + r'''plain("m2");poll();key(inp(),"Enter");console.log(JSON.stringify(sentTexts))''')
        self.assertEqual(got, ["〔等你〕第2条「你拍 乱码修法」：转英文之后提示可以吗"])

    def test_queued_reply_to_a_vanished_item_outlives_later_messages(self):
        """看着「上一份清单」还是加进了待发：之后会话再回话、再换清单都照样有效，不悄悄漏发。"""
        got = self.run_js(self.OPEN + r'''card("m2",["1. "+A]);poll();key(inp(),"Enter",{shiftKey:true});plain("m3");poll();var t0=tags();card("m4",["2. "+A]);poll();var t1=tags();
f.requestSubmit();console.log(JSON.stringify([t0,t1,sentTexts,pdItems().length]))''')
        self.assertEqual(got, [["有回复"], ["有回复"], ["〔等你〕第2条「你拍 乱码修法（上一份清单）」：转英文之后提示可以吗"], 0])


class StaticTest(unittest.TestCase):
    def test_pop_documents_the_two_keys(self):
        js = pend.PEND_JS
        for k in ("isComposing", "keyCode===229", "shiftKey", "requestSubmit", "ppAwSend"):
            self.assertIn(k, js)

    def test_only_awaiting_pop_opens_with_send_context(self):
        self.assertRegex(awbtn.AWBTN_JS, r"pdOpen\(\{[^}]*\baw:")
        self.assertIn("pdOpen({quote:a.text", dp.DP_JS)  # 讲解页批注不带 aw
        self.assertNotRegex(dp.DP_JS, r"\baw:")


if __name__ == "__main__":
    unittest.main()
