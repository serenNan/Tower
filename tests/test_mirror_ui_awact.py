"""「在等你」每条的「完成」「解释」：真实按钮脚本 + 假 DOM；完成不发消息，解释只发这一条。"""
import json
import re
import shutil
import subprocess
import unittest

from tests.test_mirror_ui_awbtn import DOM, aw
from tower_app.features.web.chat.mirror_sessions_ui import CSS

SETUP = r'''
SUF="";var timers=[],posts=[],reply=null,note={textContent:""},blocked=false,sent=[],queue=[];
globalThis.setTimeout=(fn,ms)=>{timers.push([fn,ms]);return timers.length};
globalThis.fetch=(url,o)=>{posts.push([url,JSON.parse(o.body)]);return reply?reply():Promise.resolve({ok:true,json:()=>Promise.resolve({done:JSON.parse(o.body).on?[JSON.parse(o.body).key]:[]})})};
f.dataset={tok:"T"};
function ppBlocked(){return blocked} function ppFail(){return "现在发不出去"}
function pdAddQuote(text,why){queue.push({kind:"quote",text:text,reply:why})}
function ppSolo(same,add){add();let one=queue.filter(same);queue=[];if(one.length!==1)return false;sent.push(one[0].text+"\n\n"+one[0].reply);return true}
let owner=awcard("turn",["1. 你拍 上线：可以（建议）/先不上","2. 你做：手机刷新看看"]),card=owner.querySelector(".aw"),rows=card.querySelectorAll("li");
rows[0].dataset.ak="aaaaaaaaaaaa";rows[1].dataset.ak="bbbbbbbbbbbb";
function names(row){return row.querySelectorAll("button").map(x=>x.textContent)}
function press(row,text){let b=row.querySelectorAll("button").find(x=>x.textContent===text);if(!b)throw Error("没有按钮 "+text);b.onclick({preventDefault(){}})}
function tap(row){let l=row.querySelector(".awbtn-label");return [!!row.onclick,!!l.onkeydown,row.classList.contains("aw-tap"),...["tabindex","role","title"].map(k=>l.getAttribute(k)||"")]}
function look(){return {head:card.querySelector("b").textContent,hidden:rows.map(r=>r.classList.contains("aw-answered")),card:card.classList.contains("aw-answered")}}
'''


ON, OFF = [True, True, True, "0", "button", "点这一行回复"], [False, False, False, "", "", ""]


@unittest.skipUnless(shutil.which("node"), "没有 node")
class AwActTest(unittest.TestCase):
    def run_js(self, action):
        out = subprocess.run(["node", "-e", DOM + aw.AWBTN_JS + SETUP + "(async()=>{" + action + "})().catch(e=>{console.error(e);process.exit(1)});"],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_buttons_only_when_the_server_supports_it(self):
        got = self.run_js('awRefresh();let a=names(rows[1]);awD=[];awRefresh();console.log(JSON.stringify([a,names(rows[1]),names(rows[0])]))')
        self.assertEqual(got, [["回复…"], ["完成", "解释"], ["可以（建议）", "先不上", "完成", "解释"]])

    def test_done_disappears_without_sending_and_card_goes_when_all_done(self):
        got = self.run_js(r'''
awD=[];awRefresh();press(rows[1],"完成");let now=look(),undo=names(rows[1]);await flush();
timers.shift()[0]();let after=look();press(rows[0],"完成");await flush();timers.shift()[0]();
console.log(JSON.stringify([now,undo,after,look(),posts,sent,calls]))''')
        now, undo, after, end, posts, sent, calls = got
        self.assertEqual((now["head"], now["hidden"], undo), ("在等你 · 1 件", [False, False], ["撤销"]))
        self.assertEqual((after["hidden"], after["card"]), ([False, True], False))
        self.assertEqual(posts[0], ["/s/pane/aw-done", {"key": "bbbbbbbbbbbb", "on": True}])
        self.assertEqual((sent, calls), ([], []))  # 一个字都没发给会话
        self.assertTrue(end["hidden"][0])

    def test_undo_brings_the_row_back_and_late_timer_does_not_hide_it(self):
        got = self.run_js(r'''
awD=[];awRefresh();press(rows[1],"完成");press(rows[1],"撤销");await flush();await flush();timers.forEach(t=>t[0]());
console.log(JSON.stringify([look(),names(rows[1]),posts.map(p=>p[1].on)]))''')
        self.assertEqual(got, [{"head": "在等你 · 2 件", "hidden": [False, False], "card": False}, ["完成", "解释"], [True, False]])

    def test_failed_save_restores_the_row_and_says_so(self):
        got = self.run_js(r'''
reply=()=>Promise.resolve({ok:false,status:500});awD=[];awRefresh();press(rows[1],"完成");await flush();
console.log(JSON.stringify([names(rows[1]),note.textContent]))''')
        self.assertEqual(got, [["完成", "解释"], "没划掉，请再点一次「完成」"])

    def test_wide_screen_puts_buttons_beside_the_text(self):
        """整页样式里有一条强制按块排的老规则：同一行的排法要压得过它，又不能压过收起、已回复那几条隐藏规则。"""
        rows = re.findall(r"([^{}\n]*awbtn-row[^{}\n]*)\{([^{}]*display:[^{}]*)\}", re.sub(r"@media[^{]*\{", "\n", CSS))
        self.assertTrue(any(sel.strip() == ".awbtn-row" and "display:block!important" in body for sel, body in rows))
        beside = [sel for sel, body in rows if sel.startswith(".tpa .awbtn-row") and "display:flex!important" in body]
        self.assertEqual(len(beside), 1)
        self.assertIn(":where(:not(.aw-answered))", beside[0])
        bare = re.sub(r":where\((?:[^()]|\([^()]*\))*\)", "", beside[0])  # :where 不算优先级：剩两个类，低于折叠隐藏的五个
        self.assertEqual(bare, ".tpa .awbtn-row")

    def test_tapping_anywhere_on_the_row_replies(self):
        """点整行就是回复；点到按钮、链接，正在选字，或这一下只是点外面收起回复框的，都不弹；划掉后也不弹。"""
        got = self.run_js(r'''
awD=[];let up=false,sel={isCollapsed:true};globalThis.ppOpen=()=>up;globalThis.window={getSelection:()=>sel};awRefresh();
let row=rows[1],label=row.querySelector(".awbtn-label"),out=[];row.getBoundingClientRect=()=>({left:1});let hit=(on,extra)=>{let e={defaultPrevented:false,preventDefault(){this.defaultPrevented=true},target:{closest:q=>q==="button,a"&&on?{}:null},...extra};row.onpointerdown();row.onclick(e);out.push(opens.length)};
hit(false);hit(true);hit(false,{defaultPrevented:true});sel={isCollapsed:false};hit(false);sel={isCollapsed:true};up=true;hit(false);up=false;hit(false);
let key=(k,extra)=>{label.onkeydown({key:k,target:label,preventDefault(){},...extra});out.push(opens.length)};key("Enter");key("Enter",{metaKey:true});key("a");key(" ");
out.push(tap(row));press(row,"完成");out.push(tap(row));
console.log(JSON.stringify([out,opens[0].quote,opens[0].aw.head]))''')
        self.assertEqual(got, [[1, 1, 1, 1, 1, 2, 3, 3, 3, 4, ON, OFF], "2. 你做：手机刷新看看", "第2条「你做：手机刷新看看」："])

    def test_only_open_rows_can_be_tapped(self):
        """访客没有两个小按钮，点整行照样能回；选好了待发、已经回过的不再能点，提示也撤掉。"""
        got = self.run_js(r'''
globalThis.ppOpen=()=>false;globalThis.window={getSelection:()=>null};awRefresh();let out=[tap(rows[0]),tap(rows[1])];
rows[1].getBoundingClientRect=()=>({left:1});rows[1].onpointerdown();rows[1].onclick({target:{closest:()=>null}});out.push(opens.length);
PD=[{id:"p",kind:"aw",bid:"turn",n:"1",reply:"可以"}];awRefresh();out.push(tap(rows[0]));PD=[];awRefresh();out.push(tap(rows[0]));
let me=c.appendChild(new Element("div","b me"));me.dataset.sendText="〔等你〕"+opens[0].aw.head+"看过了";awRefresh();out.push(tap(rows[1]));
console.log(JSON.stringify(out))''')
        self.assertEqual(got, [ON, ON, 1, OFF, ON, OFF])

    def test_redraw_keeps_keyboard_focus_on_the_row(self):
        got = self.run_js(r'''
globalThis.ppOpen=()=>false;globalThis.window={getSelection:()=>null};awD=[];awRefresh();let label=rows[1].querySelector(".awbtn-label");
label.focus();awRefresh();awRefresh();let kept=focused===label;press(rows[1],"完成");console.log(JSON.stringify([kept,focused===label,awTapped.length]))''')
        self.assertEqual(got, [True, False, 1])

    def test_failed_undo_keeps_the_undo_button(self):
        got = self.run_js(r'''
awD=[];awRefresh();press(rows[1],"完成");await flush();reply=()=>Promise.resolve({ok:false,status:500});
press(rows[1],"撤销");await flush();let kept=[names(rows[1]),look().hidden,note.textContent];
reply=null;press(rows[1],"撤销");await flush();timers.forEach(t=>t[0]());console.log(JSON.stringify([kept,names(rows[1]),look().hidden]))''')
        self.assertEqual(got, [[["撤销"], [False, False], "没撤销成，请再点一次「撤销」"], ["完成", "解释"], [False, False]])

    def test_ticked_on_another_device_is_hidden_and_a_new_ask_shows(self):
        got = self.run_js(r'''
hooks.forEach(h=>h({awdone:["bbbbbbbbbbbb"]}));let there=look();hooks.forEach(h=>h({}));let same=look();
hooks.forEach(h=>h({awdone:[]}));console.log(JSON.stringify([there,same,look()]))''')
        self.assertEqual([x["hidden"] for x in got], [[False, True], [False, True], [False, False]])
        self.assertEqual([x["head"] for x in got], ["在等你 · 1 件", "在等你 · 1 件", "在等你 · 2 件"])

    def test_explain_sends_the_item_once_and_keeps_it_listed(self):
        got = self.run_js(r'''
awD=[];awRefresh();press(rows[1],"解释");let b=rows[1].querySelectorAll("button").pop();
console.log(JSON.stringify([sent,b.textContent,b.disabled,look().hidden,posts.length]))''')
        self.assertEqual(len(got[0]), 1)
        self.assertTrue(got[0][0].startswith("2. 你做：手机刷新看看\n\n解释一下这条是在说什么"))
        self.assertEqual(got[1:], ["已问", True, [False, False], 0])

    def test_explain_blocked_says_why_and_can_be_pressed_again(self):
        got = self.run_js('blocked=true;awD=[];awRefresh();press(rows[1],"解释");console.log(JSON.stringify([sent,note.textContent,names(rows[1])]))')
        self.assertEqual(got, [[], "现在发不出去", ["完成", "解释"]])

    def test_real_solo_send_keeps_draft_and_pending_items(self):
        """换成真的待发列表和发送链路：只发这一条，草稿、附件、别的待发条目原样留着。"""
        from tests.test_mirror_ui_awreply_send import SETUP as REAL, pend, real_submit_handler
        js = REAL + pend.PEND_JS + real_submit_handler() + r'''
mountAll();t.value="草稿";atts=["图"];pdAddTask("别的");
let gone=ppSolo(x=>x.kind==="quote"&&x.text==="题",()=>pdAddQuote("题","问"));
console.log(JSON.stringify([gone,sentTexts,t.value,atts,pdItems().map(x=>x.text)]))'''
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [True, ["〔引用〕\n> 题\n\n问"], "草稿", ["图"], ["别的"]])


if __name__ == "__main__":
    unittest.main()
