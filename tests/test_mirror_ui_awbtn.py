"""用真实按钮脚本与假 DOM / 待发列表桩验证；点选项只加入待发列表，不直接发送；不访问真实会话。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_awbtn as aw


DOM = r'''
class Element {
 constructor(tag="div", cls="", text="") {this.tagName=tag.toUpperCase();this.className=cls;this.children=[];this.dataset={};this._text=text;this.disabled=false;this.parentNode=null}
 get classList(){let x=this;return {contains:k=>x.className.split(" ").includes(k),add:k=>{if(!x.classList.contains(k))x.className+=" "+k},remove:k=>{x.className=x.className.split(" ").filter(a=>a!==k).join(" ")},toggle:(k,on)=>{if(on)x.classList.add(k);else x.classList.remove(k)}}}
 get childNodes(){return this.children} get firstChild(){return this.children[0]||null}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join("")}
 set textContent(t){this._text=t;this.children=[]}
 get innerHTML(){return this.textContent} set innerHTML(v){this.textContent=v}
 appendChild(x){if(x.parentNode)x.remove();this.children.push(x);x.parentNode=this;return x}
 insertBefore(x,ref){if(ref!==null&&ref!==undefined&&ref.parentNode!==this)throw new Error("NotFoundError: the node before which the new node is to be inserted is not a child of this node");if(x.parentNode)x.remove();let i=ref?this.children.indexOf(ref):this.children.length;this.children.splice(i,0,x);x.parentNode=this;return x}
 get nextSibling(){let p=this.parentNode;return p?p.children[p.children.indexOf(this)+1]||null:null}
 remove(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(x=>x!==this);this.parentNode=null}
 get isConnected(){return this===c||!!this.parentNode&&this.parentNode.isConnected}
 matches(q){let p=q.split(".");return (!p[0]||this.tagName===p[0].toUpperCase())&&p.slice(1).every(k=>this.classList.contains(k))}
 querySelectorAll(q){let out=[];for(let x of this.children){if(x.matches(q))out.push(x);out.push(...x.querySelectorAll(q))}return out}
 querySelector(q){return this.querySelectorAll(q)[0]||null}
 focus(){focused=this}
 setAttribute(k,v){this._attr=this._attr||{};this._attr[k]=String(v)}
 getAttribute(k){return this._attr&&k in this._attr?this._attr[k]:null}
 removeAttribute(k){if(this._attr)delete this._attr[k];if(k==="tabindex"&&focused===this)focused=null}  // 跟 Chrome 一样：撤掉 tabindex 当场丢焦点
 closest(q){let x=this;while(x&&!x.matches(q))x=x.parentNode;return x||null}
}
var _LS={},localStorage={getItem:k=>k in _LS?_LS[k]:null,setItem:(k,v)=>{_LS[k]=String(v)},removeItem:k=>{delete _LS[k]},clear:()=>{_LS={}}};
var coarse=false,blurred=0,matchMedia=()=>({matches:coarse}),keys=[],document={createElement:t=>new Element(t),activeElement:{blur(){blurred++}},addEventListener:(k,f)=>{if(k==='keydown')keys.push(f)}},P="pane",c=new Element(),f={},t={value:"",focus:()=>focused=t,dispatchEvent:()=>true},Event=function(){},note={textContent:""},mounts=[],hooks=[],focused=null,calls=[],pending=[],atts=["draft.pdf"];
var sends=[],opens=[],PD=[];function sendText(text,files){sends.push([text,files]);return Promise.resolve(true)}
function pdFind(bid,n){return PD.find(x=>x.bid===bid&&x.n===String(n))||null}
function pdAddAw(bid,n,head,text,reply){PD=PD.filter(x=>!(x.bid===bid&&x.n===String(n)));PD.push({id:"i"+calls.length,kind:"aw",bid:bid,n:String(n),head:head,text:text,reply:reply});calls.push([head+reply,[]]);awRefresh()}
function pdRemove(id){PD=PD.filter(x=>x.id!==id);awRefresh()}
function pdOpen(o){opens.push(o)}
var SUF="做不做"  // 旧用例的题面没有可识别的选项，统一补个「做不做」让它们仍出做/不做
function bubble(id,items,cls="b ai",single=false){let b=c.appendChild(new Element("div",cls));b.dataset.id=id;
 if(items){let card=b.appendChild(new Element("div","aw"));let list=single?card:card.appendChild(new Element("ol","awaiting-items"));for(let text of items)list.appendChild(new Element(single?"span":"li")).appendChild(new Element("#text","",text+SUF))}return b}
function awcard(id,items){let b=c.appendChild(new Element("div","b ai"));b.dataset.id=id;let card=b.appendChild(new Element("div","aw"));card.appendChild(new Element("b","","在等你"));let ol=card.appendChild(new Element("ol","awaiting-items"));for(let text of items)ol.appendChild(new Element("li")).appendChild(new Element("#text","",text+SUF));return b}
function buttons(b){return b.querySelectorAll("button").filter(x=>!x.classList.contains("awbtn-other")&&!x.closest(".aw-drop"))}  // 「上轮有 N 件没再列」另在 awhist 测
function others(b){return b.querySelectorAll("button").filter(x=>x.classList.contains("awbtn-other"))}
function click(b,i=0){let x=buttons(b)[i];if(!x)throw Error("missing button");x.onclick({preventDefault:()=>{}})}
async function flush(){for(let i=0;i<12;i++)await Promise.resolve()}
'''


@unittest.skipUnless(shutil.which("node"), "没有 node")
class AwaitingButtonsTest(unittest.TestCase):
    def test_answer_keeps_original_pill_and_text_while_question_is_hidden(self):
        got = self.run_js(r'''
SUF="";let owner=awcard('turn',['1. 你拍 备注改法：改/不改']),reply=bubble('sent',null,'b me');
let pill=reply.appendChild(new Element('span','src src-wait','〔等你〕'));
let body=reply.appendChild(new Element('span','','第1条「你拍 备注改法」：客户最终是什么改的，你看得到吗？'));
body.nodeType=3;body.splitText=()=>{throw Error('original reply must stay intact')};
reply.dataset.sendText=pill.textContent+body.textContent;
awRefresh();awRefresh();
console.log(JSON.stringify([owner.querySelector('.aw').classList.contains('aw-answered'),
    pill.parentNode===reply,pill.nextSibling===body,reply.textContent===reply.dataset.sendText]));''')
        self.assertEqual(got, [True, True, True, True])

    def test_confirmed_reply_hides_only_its_question_and_restores_on_removal(self):
        got = self.run_js(r'''
SUF="";let owner=awcard("turn",["1. 你拍 搜索：先查（建议）/跳过","2. 你拍 主题：改/不改"]);
let card=owner.querySelector('.aw'),reply=bubble('sent',null,'b me');
reply.dataset.sendText='〔等你〕第1条「你拍 搜索」：先查（建议）';
function snapshot(){awRefresh();return [card.classList.contains('aw-answered'),card.querySelectorAll('.aw-answered').length,card.querySelector('b').textContent]}
let partial=snapshot();reply.dataset.sendText+='\n〔等你〕第2条「你拍 主题」：不改\n\n补充说明';
let full=snapshot();reply.remove();console.log(JSON.stringify([partial,full,snapshot()]));''')
        self.assertEqual(got, [[False, 1, '在等你 · 1 件'], [True, 2, '没有要你拍的'], [False, 0, '在等你 · 2 件']])

    def test_unconfirmed_and_unrelated_replies_keep_question(self):
        got = self.run_js(r'''
SUF="";let owner=awcard('turn',['1. 你拍 搜索：查/跳过']),reply=bubble('sent',null,'b me');
let raw='〔等你〕第1条「你拍 搜索」：查';
let cases=[['pend',raw],['guest',raw],['rwcut',raw],['','> '+raw],['','```\n'+raw+'\n```'],['',raw.replace('搜索','别题')]];
console.log(JSON.stringify(cases.map(([kind,content])=>{reply.className='b me '+kind;reply.dataset.sendText=content;awRefresh();return owner.querySelectorAll('.awbtn-sent').length})));''')
        self.assertEqual(got, [0] * 6)

    def run_js(self, action):
        source = DOM + aw.AWBTN_JS + "\n(async()=>{" + action + "})().catch(e=>{console.error(e);process.exit(1)});"
        out = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_options_follow_the_question(self):
        """快捷回答按提的问题出选项：[甲|乙]、「甲，还是乙」、「去不去」、「同意吗」，都不是才做/不做。按钮显示「字母. 选项」，题面自带的 A/B 前缀不重复。"""
        cases = {
            "2. 后台命令怎么做？[只做看输出末尾|都不做]": ["只做看输出末尾", "都不做"],
            "2. 你定后台命令：只做看输出末尾，还是都不做": ["只做看输出末尾", "都不做"],
            "3. 语音进程：A 等自然退出（建议）／B 现在结束": ["A. 等自然退出（建议）", "B. 现在结束"],
            "4. 拍板：告警拉回本机选 A、B 还是 C（建议 A）": ["A.", "B.", "C."],
            "5. 文件个数上限去不去": ["去", "不去"],
            "6. 方案同意吗": ["同意", "不同意"],
            "7. 你说合：待合 worktree-x 81064f5e": ["合", "先不合"],
            "8. 批部署 8090": ["部", "先不部"],
            "9. 你确认删分支": ["同意", "不同意"],
            "10. 小改，做不做": ["做", "不做"],
            "11. 你告诉我乙方回了没有": [],
            "12. 题面带字母：[B. 乙方案|A、甲方案]": ["B. 乙方案", "A. 甲方案"],
            "13. 拍 AMS 复核 A/B": ["A.", "B."],
            "14. 三选一：[甲|乙|丙]": ["A. 甲", "B. 乙", "C. 丙"],
        }
        for text, want in cases.items():
            got = self.run_js('SUF="";let b=bubble("a",[%s]);awRefresh();console.log(JSON.stringify(buttons(b).map(x=>(x.dataset.k||"")+x.textContent)))' % json.dumps(text))
            self.assertEqual(got, want, text)

    def test_action_items_do_not_get_guessed_options(self):
        """「你做」是让用户去干一件事，不从句子里猜选项；只留明写的 [甲|乙]、说「合」/说「部」、「确认……要不要」。「批量」不是「批」。"""
        cases = {
            "1. 你做：客户还是不行的话，发一张扩展页的截图来": [],
            "2. 你做：客户三个列表各勾 2 张试批量打开，告诉我结果": [],
            "3. 你做：改马士基/CMA/sudo 密码": [],
            "4. 你做：确认客户已补包装类型和 VGM": [],
            "5. 你做：告知 #3、#13 已部署，请核对页面": [],
            "6. 你做：问同事要不要在新机装": [],
            "7. 你做 第二账号 OAuth；我先只读确认安装情况": [],
            "8. 你做：要合就说「合」": ["合", "先不合"],
            "9. 你做：对部署台说「部」并点名端": ["部", "先不部"],
            "10. 你做：在 #I 线说「合」,我就合 wt/I-session": ["合", "先不合"],
            "11. 你做：确认报告要不要再补实测截图": ["要", "不要"],
            "12. 你做：试完告诉我 [好了|还不行]": ["好了", "还不行"],
            "13. 你看下批量打印是否按输入顺序": [],
            "14. 你批方案": ["同意", "不同意"],
            "15. 你做主：先上线，还是再等等": ["先上线", "再等等"],
        }
        got = self.run_js('SUF="";console.log(JSON.stringify(%s.map(x=>awOpts(x).opts)))' % json.dumps(list(cases)))
        for (text, want), opts in zip(cases.items(), got):
            with self.subTest(text):
                self.assertEqual(opts, want)

    def test_message_names_the_question_it_answers(self):
        """发出去的话带上题干：选项占满冒号后面取冒号前；整句题面超 24 字截断，「（建议）」不进题干。"""
        cases = {
            "2. 你定后台命令：只做看输出末尾，还是都不做": "第2条「你定后台命令」：只做看输出末尾",
            "5. 文件个数上限（建议 50）去不去": "第5条「文件个数上限去不去」：去",
            "7. 你做：要合就说「合」": "第7条「你做：要合就说合」：合",
            "6. 这个很长的题面需要被截断因为它实在太长太长太长了同意吗": "第6条「这个很长的题面需要被截断因为它实在太长太长太长了…」：同意",
        }
        for text, want in cases.items():
            got = self.run_js('SUF="";let b=bubble("a",[%s]);awRefresh();click(b,0);console.log(JSON.stringify(calls[0][0]))' % json.dumps(text))
            self.assertEqual(got, want, text)

    def test_letter_prefix_is_display_only_message_keeps_option_text(self):
        got = self.run_js('SUF="";let b=bubble("a",["3. 语音进程：A 等自然退出（建议）／B 现在结束"]);awRefresh();click(b,0);console.log(JSON.stringify(calls.map(x=>x[0])))')
        self.assertEqual(got, ["第3条「语音进程」：选 A，等自然退出（建议）"])

    def test_recommended_option_is_highlighted(self):
        got = self.run_js('SUF="";let b=bubble("a",["1. 选 A、B 还是 C（建议 B）","2. 甲／乙（建议）"]);awRefresh();console.log(JSON.stringify(buttons(b).filter(x=>x.className==="rec").map(x=>x.dataset.k+x.textContent)))')
        self.assertEqual(got, ["B.", "乙（建议）"])

    def test_bracket_options_are_hidden_from_text_and_option_click_message(self):
        got = self.run_js('SUF="";t.value="";let b=bubble("a",["1. 怎么做？[甲|乙]"]);awRefresh();click(b,1);console.log(JSON.stringify([calls[0][0],b.querySelectorAll(".awbtn-label")[0].textContent]))')
        self.assertEqual(got, ["第1条「怎么做？」：乙", "1. 怎么做？"])

    def test_latest_reply_only_and_latest_without_card_hides_old(self):
        got = self.run_js('let old=bubble("old",["1. 旧项"]),last=bubble("last",["1. 新项","2、另一项"]);mounts.forEach(f=>f());let before=[buttons(old).length,buttons(last).length];bubble("new",null);hooks.forEach(f=>f({}));console.log(JSON.stringify([before,buttons(last).length]));')
        self.assertEqual(got, [[0, 4], 0])

    def test_markers_and_numbered_single_line(self):
        got = self.run_js('let result=[];for(let mark of ["1.","2、","3）","4)","⑤"]){c=new Element();let b=bubble(mark,[mark+" 事情"],"b ai",true);awRefresh();click(b,1);result.push([calls[calls.length-1][0],b.querySelector("span").dataset.n])}c=new Element();let b=bubble("none",["没编号"],"b ai",true);awRefresh();console.log(JSON.stringify([result,buttons(b).length]));')
        self.assertEqual(got, [[["第1条「事情做不做」：不做", "1"], ["第2条「事情做不做」：不做", "2"], ["第3条「事情做不做」：不做", "3"], ["第4条「事情做不做」：不做", "4"], ["第5条「事情做不做」：不做", "5"]], 0])

    def test_click_option_only_adds_to_pending_list_and_never_sends(self):
        got = self.run_js('t.value="未写完";let b=bubble("a",["1. 待决定"]);awRefresh();click(b);await flush();console.log(JSON.stringify([calls,sends,t.value,atts]));')
        self.assertEqual(got, [[["第1条「待决定做不做」：做", []]], [], "未写完", ["draft.pdf"]])

    def test_picked_row_shows_selected_and_cancel_restores_buttons(self):
        got = self.run_js('''let b=bubble("a",["1. 待决定"]);awRefresh();click(b);let picked=[buttons(b).length,b.textContent,b.querySelectorAll(".awbtn-undo").length];
b.querySelector(".awbtn-undo").onclick({preventDefault:()=>{}});console.log(JSON.stringify([picked,buttons(b).length,PD.length]));''')
        self.assertEqual(got[0][0], 1)  # 只剩「取消」一个钮（buttons 不含「回复…」）
        self.assertIn("已选「做」", got[0][1])
        self.assertEqual(got[0][2], 1)
        self.assertEqual(got[1:], [2, 0])

    def test_picked_row_shows_the_reply_text(self):
        got = self.run_js('let b=bubble("a",["1. 待决定"]);awRefresh();click(b,1);console.log(JSON.stringify(b.textContent));')
        self.assertIn("已选「不做」", got)

    def test_pick_again_replaces_instead_of_duplicating(self):
        got = self.run_js('let b=bubble("a",["1. 待决定"]);awRefresh();click(b);b.querySelector(".awbtn-undo").onclick({preventDefault:()=>{}});click(b,1);console.log(JSON.stringify([PD.length,PD[0].reply]));')
        self.assertEqual(got, [1, "不做"])

    def test_picked_state_survives_redraw_and_new_dom(self):
        got = self.run_js('''let b=bubble("same",["1. 待决定"]);awRefresh();click(b);b.remove();let r=bubble("same",["1. 待决定"]);awRefresh();awRefresh();
console.log(JSON.stringify([buttons(r).length,r.textContent.includes("已选「做」"),r.querySelectorAll(".awbtn-label").length]));''')
        self.assertEqual(got, [1, True, 1])

    def test_picked_row_on_old_reply_is_hidden_once_a_new_reply_arrives(self):
        got = self.run_js('let old=bubble("old",["1. 待决定"]);awRefresh();click(old);bubble("new",null);awRefresh();console.log(JSON.stringify([old.textContent.includes("已选"),buttons(old).length,PD.length]));')
        self.assertEqual(got, [False, 0, 1])  # 行上不再显示，条目留在待发列表里（那边标失效）

    def test_sent_receipt_row_shows_sent_and_no_buttons(self):
        got = self.run_js('''awStates[JSON.stringify(["pane","old","1"])]={pending:false,message:"第1条「待决定做不做」：做"};
let old=bubble("old",["1. 待决定"]);awRefresh();let latest=bubble("new",["1. 新决定"]);awRefresh();
console.log(JSON.stringify([old.textContent,old.querySelector("li").classList.contains("awbtn-sent"),buttons(old).length,buttons(latest).length]));''')
        self.assertEqual(got, ["1. 待决定做不做已发「第1条「待决定做不做」：做」", True, 0, 2])

    def test_reply_button_opens_float_input_with_this_item_and_confirm_adds_it(self):
        got = self.run_js('''SUF="";t.value="";let b=bubble("a",["1. 怎么做？[甲|乙]"]);awRefresh();let o=others(b)[0];o.getBoundingClientRect=()=>({left:5,top:6,right:7,bottom:8});o.onclick({preventDefault:()=>{}});
let op=opens[0],before=calls.length;op.onOk("要");console.log(JSON.stringify([op.quote,op.must,op.anchor,before,calls.map(x=>x[0]),t.value,b.querySelectorAll(".awbtn-label")[0].textContent]));''')
        self.assertEqual(got[0], "1. 怎么做？")
        self.assertTrue(got[1])
        self.assertEqual(got[2], {"left": 5, "top": 6, "right": 7, "bottom": 8})
        self.assertEqual(got[3:6], [0, ["第1条「怎么做？」：要"], ""])  # 主输入框一个字没动
        self.assertEqual(got[6], "1. 怎么做？")  # 方括号选项不留在题面里

    def test_no_form_and_nested_ai_are_not_actionable(self):
        got = self.run_js('let outer=bubble("outer",null,"b peer");let nested=outer.appendChild(new Element("div","b ai"));nested.appendChild(new Element("div","aw")).appendChild(new Element("span","","1. 嵌套"));awRefresh();let b=bubble("a",["1. 待决定"]);f=null;awRefresh();console.log(JSON.stringify([buttons(outer).length,buttons(b).length]));')
        self.assertEqual(got, [0, 0])

    def test_fold_button_default_expanded_and_toggles_without_sending(self):
        got = self.run_js('let b=awcard("a",["1. 待决定"]);awRefresh();let card=b.querySelector(".aw");let btn=card.querySelector(".awfold");let before=[!!btn,card.classList.contains("fold"),btn.getAttribute("aria-expanded"),btn.textContent];let callsBefore=calls.length;btn.dispatchEvent&&btn.dispatchEvent({});btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});let after=[card.classList.contains("fold"),btn.getAttribute("aria-expanded"),btn.textContent,calls.length];console.log(JSON.stringify({before,after,callsBefore}));')
        self.assertEqual(got["before"], [True, False, "true", "收起"])
        self.assertEqual(got["after"][:3], [True, "false", "展开"])
        self.assertEqual(got["after"][3], got["callsBefore"])  # 折叠不发消息

    def test_fold_persists_by_pane_and_survives_redraw_and_switch(self):
        got = self.run_js('let b=awcard("a",["1. 待决定"]);awRefresh();b.querySelector(".awfold").onclick({preventDefault:()=>{},stopPropagation:()=>{}});awRefresh();let folded=b.querySelector(".aw").classList.contains("fold");P="other";c=new Element();let other=bubble("x",["1. 别人"]);mounts.forEach(f=>f());let otherFold=other.querySelector(".aw").classList.contains("fold");P="pane";c=new Element();let back=awcard("a",["1. 待决定"]);mounts.forEach(f=>f());console.log(JSON.stringify([folded,otherFold,back.querySelector(".aw").classList.contains("fold")]));')
        self.assertEqual(got, [True, False, True])  # A 折后重绘/切走再回仍折，别的 pane 不受影响

    def test_fold_reentrant_does_not_duplicate_button_and_new_bubble_follows_pref(self):
        got = self.run_js('let b=awcard("a",["1. 待决定"]);awRefresh();let btn=b.querySelector(".awfold");btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});awRefresh();awRefresh();let count=b.querySelectorAll(".awfold").length;bubble("new",null);hooks.forEach(f=>f({}));let nb=awcard("n2",["1. 新卡"]);awRefresh();console.log(JSON.stringify([count,nb.querySelectorAll(".awfold").length,nb.querySelector(".aw").classList.contains("fold")]));')
        self.assertEqual(got, [1, 1, True])

    def test_fold_other_card_has_no_button(self):
        got = self.run_js('let b=c.appendChild(new Element("div","b ai"));b.dataset.id="o";let card=b.appendChild(new Element("div","aw-others"));card.appendChild(new Element("b","","在等别人"));card.appendChild(new Element("span","","1. 等客户"));awRefresh();console.log(JSON.stringify([card.querySelectorAll(".awfold").length]));')
        self.assertEqual(got, [0])

    def test_server_rendered_fold_button_still_binds_onclick(self):
        """chat_cards 已带 .awfold 按钮时（真实服务端渲染），awFold 也必须绑定点击、幂等。"""
        got = self.run_js('let b=c.appendChild(new Element("div","b ai"));b.dataset.id="a";let card=b.appendChild(new Element("div","aw"));card.appendChild(new Element("b","","在等你"));let pre=card.appendChild(new Element("button","awfold","收起"));pre.dataset.awfold="1";pre.setAttribute("aria-expanded","true");let ol=card.appendChild(new Element("ol","awaiting-items"));ol.appendChild(new Element("li")).appendChild(new Element("#text","","1. 待决定做不做"));awRefresh();awRefresh();let one=card.querySelectorAll(".awfold").length;pre.onclick({preventDefault:()=>{},stopPropagation:()=>{}});console.log(JSON.stringify([one,card.classList.contains("fold"),pre.getAttribute("aria-expanded"),pre.textContent]));')
        self.assertEqual(got, [1, True, "false", "展开"])

    def test_fold_works_without_reply_form(self):
        """没有回复表单(f/t 为空)时折叠仍可用，只是不出同意/不同意按钮。"""
        got = self.run_js('f=null;t=null;let b=awcard("a",["1. 待决定"]);awRefresh();let card=b.querySelector(".aw");let btn=card.querySelector(".awfold");btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});console.log(JSON.stringify([!!btn,card.classList.contains("fold"),card.querySelectorAll(".awbtn-controls").length]));')
        self.assertEqual(got, [True, True, 0])

    def test_fold_and_unfold_keeps_clicked_card_anchored(self):
        """展开/收起当前卡不牵动上方历史卡，阅读位置原地不动；贴底展开超出视口时补到底。"""
        got = self.run_js(
            'let b1=awcard("old",["1. 历史待办"]),b2=awcard("cur",["1. 当前待办"]);awRefresh();'
            'let c1=b1.querySelector(".aw"),c2=b2.querySelector(".aw"),btn=c2.querySelector(".awfold");'
            'c1.querySelector(".awfold").onclick({preventDefault:()=>{},stopPropagation:()=>{}});'  # 历史卡默认折叠，先单独展开，看会不会被当前卡牵动
            'c.scrollTop=1000;c.scrollHeight=2000;c.clientHeight=500;'
            'let downCalls=0;globalThis.gap=()=>c.scrollHeight-c.scrollTop-c.clientHeight;globalThis.down=()=>{downCalls++;c.scrollTop=c.scrollHeight-c.clientHeight};'
            'c.getBoundingClientRect=()=>({top:0,bottom:500});'
            # 模拟：上方历史卡片展开时占 600px，收起时占 40px；当前卡片 top 随上方卡片高度变化
            'c2.getBoundingClientRect=()=>({top:(c1.classList.contains("fold")?40:600)+200-c.scrollTop,bottom:(c1.classList.contains("fold")?40:600)+320-c.scrollTop});'
            # 1) 中间浏览（非贴底）点收起：c1 保持展开，scrollTop 不变，不触发 down
            'btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});let stFold=c.scrollTop,dFold=downCalls;'
            # 2) 再点展开：同样不变
            'btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});let stUnfold=c.scrollTop,dUnfold=downCalls;'
            # 3) 贴底状态下展开且卡片底部超出视口底边（bottom=660 > 500）：先补偿 scrollTop，再 down(false) 露出展开内容
            'c.scrollTop=1480;btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});'  # 收起
            'c.scrollTop=1480;c2.getBoundingClientRect=()=>({top:(c1.classList.contains("fold")?40:600)+1800-c.scrollTop,bottom:(c1.classList.contains("fold")?40:600)+2100-c.scrollTop});'
            'btn.onclick({preventDefault:()=>{},stopPropagation:()=>{}});let dPin=downCalls;'
            'console.log(JSON.stringify([stFold,dFold,stUnfold,dUnfold,dPin]));'
        )
        self.assertEqual(got, [1000, 0, 1000, 0, 1])

    def test_old_card_is_dimmed_and_folded_by_default_without_affecting_latest(self):
        got = self.run_js(
            'let b1=awcard("old",["1. 旧决定：一起上（建议）/先别部"]),b2=awcard("cur",["1. 新决定：做/不做"]);awRefresh();'
            'let c1=b1.querySelector(".aw"),c2=b2.querySelector(".aw");'
            'let init=[c1.classList.contains("aw-old"),c1.classList.contains("fold"),c2.classList.contains("aw-old"),c2.classList.contains("fold")];'
            'c1.querySelector(".awfold").onclick({preventDefault:()=>{},stopPropagation:()=>{}});awRefresh();'
            'let after=[c1.classList.contains("fold"),c2.classList.contains("fold")];'
            'console.log(JSON.stringify({init,after}));'
        )
        self.assertEqual(got["init"], [True, True, False, False])
        self.assertEqual(got["after"], [False, False])

    def test_note_option_row_is_clickable_and_selects_matching_option(self):
        got = self.run_js(
            'let b=c.appendChild(new Element("div","b ai"));b.dataset.id="n1";'
            'let card=b.appendChild(new Element("div","aw"));card.appendChild(new Element("b","","在等你"));'
            'let ol=card.appendChild(new Element("ol","awaiting-items"));let li=ol.appendChild(new Element("li"));'
            'li.appendChild(new Element("#text","","1. 你拍 复制按钮随新版上：一起上（建议）/先别部"));'
            'let det=li.appendChild(new Element("button","aw-det-btn","详情"));det.setAttribute("aria-expanded","false");'
            'let note=li.appendChild(new Element("div","aw-note"));note.hidden=true;'
            'let nl1=note.appendChild(new Element("div","aw-nl","一起上：演示环境和主站马上部，按钮顺带上线"));'
            'let nl2=note.appendChild(new Element("div","aw-nl","先别部：演示环境和主站都暂缓"));'
            'awRefresh();'
            'let cls=[nl1.classList.contains("aw-nl-opt"),nl1.classList.contains("rec"),nl2.classList.contains("aw-nl-opt"),nl2.classList.contains("rec"),li.classList.contains("aw-note-choices")];'
            'nl2.onclick({preventDefault:()=>{},stopPropagation:()=>{}});'
            'console.log(JSON.stringify({cls,picked:calls[0]&&calls[0][0]}));'
        )
        self.assertEqual(got["cls"], [True, True, True, False, True])
        self.assertIn("先别部", got["picked"])

    def test_redraw_keeps_reading_position_when_content_briefly_shrinks(self):
        """重画先清按钮，内容短 92px 的那一瞬浏览器把滚动位置夹小：画完停在最底的回到底，往上翻过一点的也回到原处。"""
        got = self.run_js(
            'let b=awcard("cur",["1. 当前待办"]);awRefresh();'
            'let base=3662,top=0,clamp=()=>{let max=c.scrollHeight-c.clientHeight;if(top>max)top=max};'
            'Object.defineProperty(c,"scrollHeight",{get:()=>base+(c.querySelector(".awbtn-controls")?92:0)});c.clientHeight=631;'
            'Object.defineProperty(c,"scrollTop",{get:()=>{clamp();return top},set:v=>{top=v;clamp()}});'
            'let gone=Element.prototype.remove;Element.prototype.remove=function(){gone.call(this);clamp()};'  # 清掉按钮时浏览器重新排版
            'let downs=0;globalThis.gap=()=>c.scrollHeight-c.scrollTop-c.clientHeight;globalThis.down=()=>{downs++;c.scrollTop=c.scrollHeight};'
            'let out=[];for(let from of [0,20,90,900]){c.scrollTop=c.scrollHeight-c.clientHeight-from;downs=0;awRefresh();out.push([gap(),downs])}'
            'console.log(JSON.stringify(out));'
        )
        self.assertEqual(got, [[0, 1], [20, 0], [90, 0], [900, 0]])

    def test_detail_notes_do_not_interfere_with_option_parsing(self):
        got = self.run_js(
            'SUF="";let b=c.appendChild(new Element("div","b ai"));b.dataset.id="d1";'
            'let card=b.appendChild(new Element("div","aw"));'
            'let ol=card.appendChild(new Element("ol","awaiting-items"));'
            'let li=ol.appendChild(new Element("li"));'
            'li.appendChild(new Element("#text","","1. 你拍 选部署：A/B（建议 A）"));'
            'let btn=li.appendChild(new Element("button","aw-det-btn","详情"));btn.setAttribute("aria-expanded","false");'
            'let note=li.appendChild(new Element("div","aw-note","说明：A 灰度 / B 全量 / C 放弃"));note.hidden=true;'
            'awRefresh();awRefresh();'
            'let opts=li.querySelector(".awbtn-controls").querySelectorAll("button").filter(x=>!x.classList.contains("awbtn-other"));'
            'let names=opts.map(x=>(x.dataset.k||"")+x.textContent);'
            'opts[0].onclick({preventDefault:()=>{}});'
            'let open1=[!note.hidden,btn.getAttribute("aria-expanded")];'  # 有说明默认展开，第一眼就能读
            'btn.onclick({preventDefault:()=>{}});let folded=!note.hidden,exp=btn.getAttribute("aria-expanded");'
            'btn.onclick({preventDefault:()=>{}});let open2=[!note.hidden,btn.getAttribute("aria-expanded")];'
            'console.log(JSON.stringify([names,calls[0][0],!!(li.querySelector(".aw-head")&&li.querySelector(".aw-head").querySelector(".aw-det-btn")),li.querySelector(".awbtn-label").textContent,open1,[folded,exp],open2]));'
        )
        self.assertEqual(got[0], ["A.", "B."])
        self.assertEqual(got[1], "第1条「你拍 选部署：A/B」：选 A")
        self.assertTrue(got[2])
        self.assertEqual(got[3], "1. 你拍 选部署：A/B（建议 A）")
        self.assertEqual(got[4], [True, "true"])  # 原项自带说明默认展开
        self.assertEqual(got[5], [False, "false"])  # 点一下收起
        self.assertEqual(got[6], [True, "true"])

    def test_sent_items_detected_from_following_user_bubble_across_reload(self):
        """AGY 场景：用户发出〔等你〕第1条后紧跟工具调用无新 AI 文字、且内存 awStates 为空（刷新/换端），第1条应自动划掉标已发、第2条保持可点。"""
        got = self.run_js(
            'SUF="";let b=bubble("a1",["1. 你拍 讲解页优化：轻量档（建议）/进阶档","2. 你拍 关线：留着/关掉"]);'
            'let me=c.appendChild(new Element("div","b me"));me.dataset.id="u1";'
            'me.dataset.sendText="〔等你〕第1条「你拍 讲解页优化」：轻量档（建议）\\n补充一句";'
            'c.appendChild(new Element("div","b tg"));'
            'awRefresh();'
            'let lis=b.querySelectorAll("li");'
            'let b0=lis[0].querySelector(".awbtn-controls").querySelectorAll("button").length;'
            'let b1=lis[1].querySelector(".awbtn-controls").querySelectorAll("button").filter(x=>!x.classList.contains("awbtn-other")).length;'
            'console.log(JSON.stringify([lis[0].classList.contains("awbtn-sent"),lis[0].textContent.includes("已发「第1条「你拍 讲解页优化」：轻量档（建议）」"),b0,lis[1].classList.contains("awbtn-sent"),b1]));'
        )
        self.assertEqual(got, [True, True, 0, False, 2])


if __name__ == "__main__":
    unittest.main()
