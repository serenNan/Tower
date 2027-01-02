"""「在等你」只露最近一份清单、上轮没再列的留一行提示；复用 awbtn 的假 DOM，不访问真实会话。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_ui_awbtn import DOM, aw

SETUP = r'''SUF="";
let A="你拍 配色：暖灰/冷灰",B="你做：重开窗口",C="你拍 图标：删/留",ev={preventDefault:()=>{},stopPropagation:()=>{}};
let add=(id,...xs)=>awcard(id,xs.map((x,i)=>(i+1)+". "+x));
let none=id=>{let b=bubble(id,null);b.dataset.awend="1";return b};
let shown=()=>c.children.filter(b=>b.querySelectorAll(".aw").some(x=>!x.classList.contains("aw-gone"))).map(b=>b.dataset.id);
let drop=()=>c.querySelectorAll(".aw-drop").map(x=>[x.children[0].textContent,x.children[1].children.map(p=>p.textContent)]);
'''


@unittest.skipUnless(shutil.which("node"), "没有 node")
class AwaitingHistoryTest(unittest.TestCase):
    def run_js(self, action):
        source = DOM + aw.AWBTN_JS + SETUP + action
        out = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_only_newest_list_is_shown_and_repeats_are_not_hinted(self):
        got = self.run_js('add("a",A);add("b",A,B);add("c",B,A);awRefresh();awRefresh();console.log(JSON.stringify([shown(),drop()]))')
        self.assertEqual(got, [["c"], []])

    def test_expanding_the_newest_does_not_bring_old_cards_back(self):
        got = self.run_js('let a=add("a",A).querySelector(".aw"),b=add("b",A).querySelector(".aw");awRefresh();'
                          'b.querySelector(".awfold").onclick(ev);b.querySelector(".awfold").onclick(ev);awRefresh();'
                          'console.log(JSON.stringify([shown(),a.classList.contains("fold"),b.classList.contains("fold")]))')
        self.assertEqual(got, [["b"], True, False])

    def test_dropped_items_are_hinted_once_and_never_pile_up(self):
        got = self.run_js('let out=[];add("a",A,B,C);add("b",A);awRefresh();awRefresh();out.push(drop());'
                          'add("c",A);awRefresh();out.push(drop());console.log(JSON.stringify(out))')
        self.assertEqual(got, [[["上轮有 2 件没再列", ["你做：重开窗口", "你拍 图标：删/留"]]], []])

    def test_answered_or_ticked_items_are_not_hinted(self):
        got = self.run_js('awD=["k"];let a=add("a",A,B,C);a.querySelectorAll("li")[1].dataset.ak="k";awRefresh();awD=[];'
                          'let me=bubble("m",null,"b me");me.dataset.sendText="〔等你〕第1条「你拍 配色」：暖灰";'
                          'none("b");awRefresh();console.log(JSON.stringify([shown(),drop()]))')
        self.assertEqual(got, [[], [["上轮有 1 件没再列", ["你拍 图标：删/留"]]]])

    def test_hint_moves_out_when_the_whole_card_is_handled(self):
        got = self.run_js('add("a",A,B);let b=add("b",A),me=bubble("m",null,"b me");awRefresh();me.dataset.sendText="〔等你〕第1条「你拍 配色」：暖灰";awRefresh();'
                          'console.log(JSON.stringify([b.querySelector(".aw").classList.contains("aw-answered"),drop().length,c.querySelector(".aw-drop").parentNode===b]))')
        self.assertEqual(got, [True, 1, True])

    def test_cards_quoted_in_other_messages_are_left_alone(self):
        """别的会话转来的、用户自己贴的清单不是本会话的历史，不能藏。"""
        got = self.run_js('add("p",B).className="b peer";add("m",C).className="b me";add("a",A);add("b",A);awRefresh();console.log(JSON.stringify(shown()))')
        self.assertEqual(got, ["p", "m", "b"])

    def test_card_parked_in_the_panel_counts_as_the_newest_then_retires(self):
        got = self.run_js('let host=c.appendChild(new Element("div","tpa"));document.getElementById=k=>k==="tpa"?host:null;'
                          'let a=add("a",A),b=add("b",A,B),x=b.querySelector(".aw");c.appendChild(host);x.tpHome=b;host.appendChild(x);awRefresh();'
                          'let gone=k=>k.classList.contains("aw-gone"),one=[gone(a.querySelector(".aw")),gone(x)];'
                          'add("c",A);awRefresh();console.log(JSON.stringify([one,gone(x),drop()]))')
        self.assertEqual(got, [[True, False], True, [["上轮有 1 件没再列", ["你做：重开窗口"]]]])

    def test_folding_the_card_does_not_hide_the_hint(self):
        self.assertNotRegex(aw.AWBTN_CSS, r"\.fold[^{}]*aw-drop[^{}]*\{[^}]*display:none")

    def test_reply_without_a_list_keeps_the_last_list_visible(self):
        """会话还在说话、或收尾漏写清单：最近一份仍露着（收起），不能凭空消失。"""
        got = self.run_js('add("a",A);let b=add("b",A,B).querySelector(".aw");bubble("c",null);awRefresh();'
                          'console.log(JSON.stringify([shown(),b.classList.contains("fold"),drop()]))')
        self.assertEqual(got, [["b"], True, []])

    def test_hint_stays_open_after_the_bubble_is_replaced(self):
        got = self.run_js('add("a",A,B);let b=add("b",A);awRefresh();let x=c.querySelector(".aw-drop");x.children[0].onclick(ev);awRefresh();'
                          'let same=c.querySelector(".aw-drop")===x;b.remove();add("b",A);awRefresh();let y=c.querySelector(".aw-drop");'
                          'console.log(JSON.stringify([same,y!==x,y.children[1].hidden]))')
        self.assertEqual(got, [True, True, False])


if __name__ == "__main__":
    unittest.main()
