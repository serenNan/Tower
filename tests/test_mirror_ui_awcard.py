"""「在等你」卡片完善：推荐项识别、无需操作、全部按建议、单条 ⌘↵ 快捷键、已选行（摘要行已撤）。
沿用 test_mirror_ui_awbtn 的假 DOM 跑真实 AWBTN_JS（node），不碰真实会话。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_awbtn as aw
from tests.test_mirror_ui_awbtn import DOM

HELPERS = r'''
var readyN=0,submitN=0;function ready(){readyN++}
f.requestSubmit=function(){submitN++};atts.length=0;
function pdItems(){return PD}
function mk(id,paras,items){let b=c.appendChild(new Element("div","b ai"));b.dataset.id=id;let inn=b.appendChild(new Element("div","in"));
 for(let p of paras)inn.appendChild(new Element(p.tag||"p","",p.text||p));
 let card=inn.appendChild(new Element("div","aw"));card.appendChild(new Element("b","","在等你"));let ol=card.appendChild(new Element("ol","awaiting-items"));
 for(let x of items)ol.appendChild(new Element("li")).appendChild(new Element("#text","",x));return b}
function recs(b){return b.querySelectorAll("button").filter(x=>x.classList.contains("rec")).map(x=>(x.dataset.k||"")+x.textContent)}
function head(b){return b.querySelector("b").textContent}
function keydown(o){let e=Object.assign({key:"Enter",metaKey:false,ctrlKey:false,altKey:false,shiftKey:false,isComposing:false,keyCode:13,repeat:false,prevented:false,stopped:false},o||{});
 e.preventDefault=()=>{e.prevented=true};e.stopImmediatePropagation=()=>{e.stopped=true};keys.forEach(k=>k(e));return e}
function plat(p){Object.defineProperty(globalThis,"navigator",{value:{platform:p},configurable:true})}
SUF="";
'''

NODE = shutil.which("node")


@unittest.skipUnless(NODE, "没有 node")
class AwaitingCardTest(unittest.TestCase):
    def run_js(self, action):
        src = DOM + aw.AWBTN_JS + HELPERS + "\n(async()=>{" + action + "})().catch(e=>{console.error(e);process.exit(1)});"
        out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    # ---- 推荐项识别 ----
    def test_recommend_phrases_that_match_an_option_are_primary(self):
        cases = {
            "1. 选 A、B 还是 C（建议 B）": ["B."],
            "1. 选 A、B 还是 C，推荐 C": ["C."],
            "1. 方案怎么选？[A. 甲|B. 乙]，我的建议是 A": ["A. 甲"],
            "1. 方案怎么选？[A. 甲|B. 乙]，建议：B": ["B. 乙"],
            "1. 甲／乙（建议）": ["乙（建议）"],
            "1. 甲（推荐）／乙": ["甲（推荐）"],
            "1. 怎么做？[甲|乙（推荐）]": ["乙（推荐）"],
            "1. 这个小改，做不做，建议做": ["做"],
            "1. 这个小改，做不做，建议不做": ["不做"],
            "1. 方案同意吗，建议同意": ["同意"],
            "1. 方案同意吗，建议不同意": ["不同意"],
            "1. 你说合：待合 x 8106，推荐合": ["合"],
            "1. 去不去，我的建议是「去」": ["去"],
            "1. 方案甲／乙，建议 乙": ["乙，建议 乙"],  # 末项粘着后半句时按逗号前认
            "1. 后台命令怎么做：只做看输出末尾，还是都不做（建议只做看输出末尾）": ["只做看输出末尾"],  # 末项粘着的「（建议 X）」说的是 X
        }
        for text, want in cases.items():
            got = self.run_js('let b=mk("a",[],[%s]);awRefresh();console.log(JSON.stringify(recs(b)))' % json.dumps(text))
            self.assertEqual(got, want, text)

    def test_recommend_that_cannot_be_matched_or_missing_marks_nothing(self):
        cases = [
            "1. 小改，做不做",  # 没写
            "1. 小改，做不做（建议）",  # 只写了「建议」，没说哪个
            "1. 文件个数上限（建议 50）去不去",  # 建议的是数字，不是选项
            "1. 小改，做不做，建议做完再说",  # 「做」后面紧跟汉字，不当成选项
            "1. 方案甲／乙，建议 C",  # 字母对不上
            "1. 方案甲／乙，建议 B",  # 选项没有字母，不按位置猜
        ]
        for text in cases:
            got = self.run_js('let b=mk("a",[],[%s]);awRefresh();console.log(JSON.stringify([recs(b),b.querySelectorAll("button").length>0]))' % json.dumps(text))
            self.assertEqual(got, [[], True], text)

    def test_trailing_recommendation_note_is_not_part_of_the_last_option(self):
        got = self.run_js('''let b=mk("a",[],["1. 后台命令怎么做：只做看输出末尾，还是都不做（建议只做看输出末尾）"]);awRefresh();
let bs=b.querySelectorAll("button").filter(x=>!x.classList.contains("awbtn-other")&&!x.classList.contains("awfold"));bs[1].onclick({preventDefault:()=>{}});
console.log(JSON.stringify([bs.map(x=>x.textContent),calls[0][0]]))''')
        self.assertEqual(got, [["只做看输出末尾", "都不做"], "第1条「后台命令怎么做」：都不做"])

    # ---- 无需操作 ----
    def test_no_action_items_are_grey_unbuttoned_and_not_counted(self):
        got = self.run_js('''let b=mk("a",[],["1. 小改，做不做","2. 无需操作，等 Codex 跑完","3. 无","4. 无需你操作","5. 无法确认的东西"]);awRefresh();
let li=b.querySelectorAll("li");console.log(JSON.stringify([head(b),li.map(x=>x.classList.contains("awnone")),li.map(x=>x.querySelectorAll("button").length)]))''')
        self.assertEqual(got[0], "在等你 · 2 件")  # 1 和 5 要拍；「无法」不是「无」
        self.assertEqual(got[1], [False, True, True, True, False])
        self.assertEqual(got[2][1:4], [0, 0, 0])
        self.assertGreater(got[2][0], 0)

    def test_all_no_action_says_nothing_to_decide_and_is_folded_by_default(self):
        got = self.run_js('''let b=mk("a",[],["1. 无需操作","2. 无"]);awRefresh();let card=b.querySelector(".aw");
let a=[head(b),card.classList.contains("fold"),b.querySelectorAll("button").filter(x=>x.className!=="awfold").length];
b.querySelector(".awfold").onclick({preventDefault:()=>{},stopPropagation:()=>{}});awRefresh();console.log(JSON.stringify([a,card.classList.contains("fold")]))''')
        self.assertEqual(got, [["没有要你拍的", True, 0], False])  # 用户手动展开后听用户的

    def test_all_no_action_stays_open_when_user_chose_expanded(self):
        got = self.run_js('localStorage.setItem("tn-caw-pane","0");let b=mk("a",[],["1. 无需操作"]);awRefresh();console.log(JSON.stringify(b.querySelector(".aw").classList.contains("fold")))')
        self.assertFalse(got)

    def test_normal_card_with_pending_items_is_not_folded_by_default(self):
        got = self.run_js('let b=mk("a",[],["1. 做不做","2. 无"]);awRefresh();console.log(JSON.stringify(b.querySelector(".aw").classList.contains("fold")))')
        self.assertFalse(got)

    # ---- 现状摘要不再显示 ----
    def test_summary_line_is_gone_from_every_card(self):
        """摘要那行灰字整块撤掉：合并卡和原橙卡都不出，卡片头下面直接是条目。"""
        got = self.run_js('''let b=mk("a",[{tag:"h4",text:"标题"},"现状：<b>已合</b>","第二段"],["1. 做不做"]);awRefresh();let card=b.querySelector(".aw");
console.log(JSON.stringify([b.querySelectorAll(".awsum").length,card.children.map(x=>x.tagName+"."+x.className.trim()).filter(x=>x.startsWith("DIV."))]))''')
        self.assertEqual(got, [0, []])

    def test_summary_stays_gone_on_latest_and_old_cards(self):
        got = self.run_js('''let o=mk("o",["旧的现状"],["1. 做不做"]);awRefresh();let n=mk("n",["新的现状"],["1. 做不做","2. 去不去"]);awRefresh();awRefresh();
console.log(JSON.stringify([o.querySelectorAll(".awsum").length,n.querySelectorAll(".awsum").length,n.querySelector(".aw").children[0].tagName]))''')
        self.assertEqual(got, [0, 0, "B"])  # 卡片第一个孩子仍是标题，不是摘要

    # ---- 全部按建议 ----
    def test_all_by_recommend_needs_two_rows_with_recommend(self):
        got = self.run_js('''let r=[];for(let items of [["1. 做不做，建议做","2. 去不去，建议去"],["1. 做不做，建议做","2. 去不去"],["1. 做不做","2. 去不去"],["1. 做不做，建议做","2. 无需操作"]]){c=new Element();let b=mk("a",[],items);awRefresh();r.push(b.querySelectorAll(".awall").length)}console.log(JSON.stringify(r))''')
        self.assertEqual(got, [1, 0, 0, 0])

    def test_all_by_recommend_adds_each_recommended_to_pending_without_sending(self):
        got = self.run_js('''let b=mk("a",[],["1. 做不做，建议做","2. 去不去，建议不去","3. 无需操作"]);awRefresh();let all=b.querySelector(".awall");all.onclick({preventDefault:()=>{}});
console.log(JSON.stringify([PD.map(x=>x.n+":"+x.reply),sends.length,b.querySelectorAll(".awall").length,t.value]))''')
        self.assertEqual(got, [["1:做", "2:不去"], 0, 0, ""])

    def test_all_by_recommend_does_not_override_manual_choice(self):
        got = self.run_js('''let b=mk("a",[],["1. 做不做，建议做","2. 去不去，建议去","3. 同意吗，建议同意"]);awRefresh();
let btn=b.querySelectorAll("li")[0].querySelectorAll("button").find(x=>x.textContent==="不做");btn.onclick({preventDefault:()=>{}});
let all=b.querySelector(".awall");let had=!!all;all.onclick({preventDefault:()=>{}});console.log(JSON.stringify([had,PD.map(x=>x.n+":"+x.reply)]))''')
        self.assertEqual(got, [True, ["1:不做", "2:去", "3:同意"]])  # 第 1 条是手选的「不做」，没被「做」覆盖

    def test_all_by_recommend_not_on_old_reply(self):
        got = self.run_js('let o=mk("o",[],["1. 做不做，建议做","2. 去不去，建议去"]);mk("n",[],["1. 无"]);awRefresh();console.log(JSON.stringify(o.querySelectorAll(".awall").length))')
        self.assertEqual(got, 0)

    # ---- 已选行 ----
    def test_picked_row_collapses_to_one_status_line_with_cancel(self):
        got = self.run_js('''let b=mk("a",[],["1. 做不做"]);awRefresh();b.querySelectorAll("button").find(x=>x.textContent==="做").onclick({preventDefault:()=>{}});
let ctl=b.querySelectorAll(".awbtn-controls");console.log(JSON.stringify([ctl.length,ctl[0].children.map(x=>x.tagName+":"+x.textContent)]))''')
        self.assertEqual(got, [1, ["SPAN:已选「做」", "BUTTON:取消"]])

    # ---- 单条快捷键 ----
    def test_single_recommended_row_shows_hint_by_platform_and_not_on_touch(self):
        got = self.run_js('''let r=[];plat("MacIntel");let b=mk("a",[],["1. 做不做，建议做"]);awRefresh();r.push(recs(b),b.querySelectorAll("button").filter(x=>x.dataset.hint).map(x=>x.dataset.hint));
plat("Win32");awRefresh();r.push(b.querySelectorAll("button").filter(x=>x.dataset.hint).map(x=>x.dataset.hint));
coarse=true;awRefresh();r.push(b.querySelectorAll("button").filter(x=>x.dataset.hint).length);console.log(JSON.stringify(r))''')
        self.assertEqual(got, [["做"], ["⌘↵"], ["Ctrl+↵"], 0])

    def test_no_hint_when_two_rows_or_no_recommend(self):
        got = self.run_js('''let r=[];for(let items of [["1. 做不做，建议做","2. 去不去"],["1. 做不做"],["1. 做不做，建议做","2. 无需操作"]]){c=new Element();let b=mk("a",[],items);awRefresh();r.push(b.querySelectorAll("button").filter(x=>x.dataset.hint).length)}console.log(JSON.stringify(r))''')
        self.assertEqual(got, [0, 0, 1])  # 无需操作不算一条待拍：这时只剩一条，仍有提示

    def key_case(self, setup, ev):
        return self.run_js('''plat("MacIntel");let b=mk("a",[],["1. 做不做，建议做"]);awRefresh();document.activeElement=t;t.value="";PD.length=0;f.dataset={};%s
let e=keydown(%s);console.log(JSON.stringify([e.prevented,PD.map(x=>x.reply),submitN]))''' % (setup, ev))

    def test_cmd_enter_picks_recommended_and_sends_when_conditions_hold(self):
        self.assertEqual(self.key_case("", "{metaKey:true}"), [True, ["做"], 1])

    def test_ctrl_enter_on_windows(self):
        got = self.run_js('''plat("Win32");let b=mk("a",[],["1. 做不做，建议做"]);awRefresh();document.activeElement=t;t.value="";f.dataset={};let m=keydown({metaKey:true});let e=keydown({ctrlKey:true});console.log(JSON.stringify([m.prevented,e.prevented,PD.map(x=>x.reply),submitN]))''')
        self.assertEqual(got, [False, True, ["做"], 1])

    def test_key_does_nothing_outside_the_narrow_conditions(self):
        cases = {
            "ctrl on mac": ("", "{ctrlKey:true}"),
            "plain enter": ("", "{}"),
            "other key": ("", "{metaKey:true,key:'a'}"),
            "shift": ("", "{metaKey:true,shiftKey:true}"),
            "alt": ("", "{metaKey:true,altKey:true}"),
            "ime": ("", "{metaKey:true,isComposing:true}"),
            "ime229": ("", "{metaKey:true,keyCode:229}"),
            "repeat": ("", "{metaKey:true,repeat:true}"),
            "input not empty": ("t.value='写了一半';", "{metaKey:true}"),
            "pending not empty": ("PD.push({id:'x',kind:'quote',text:'q',reply:'r'});", "{metaKey:true}"),
            "focus elsewhere": ("document.activeElement={};", "{metaKey:true}"),
            "popover open": ("globalThis.ppOpen=()=>true;", "{metaKey:true}"),
            "cannot send": ("f.dataset.canSend='0';", "{metaKey:true}"),
        }
        for name, (setup, ev) in cases.items():
            got = self.key_case(setup, ev)
            self.assertEqual([got[0], got[2]], [False, 0], name)
            self.assertEqual([x for x in got[1] if x != "r"], [], name)

    def test_key_does_nothing_with_two_rows_no_recommend_or_attachments(self):
        got = self.run_js('''plat("MacIntel");let r=[];for(let items of [["1. 做不做，建议做","2. 去不去"],["1. 做不做"],["1. 做不做，建议做","2. 无需操作"]]){c=new Element();PD.length=0;submitN=0;f.dataset={};let b=mk("a",[],items);awRefresh();document.activeElement=t;t.value="";let e=keydown({metaKey:true});r.push([e.prevented,submitN])}
c=new Element();PD.length=0;submitN=0;f.dataset={};mk("a",[],["1. 做不做，建议做"]);awRefresh();atts.length=1;let e=keydown({metaKey:true});r.push([e.prevented,submitN]);console.log(JSON.stringify(r))''')
        self.assertEqual(got, [[False, 0], [False, 0], [True, 1], [False, 0]])  # 第三种：无需操作不算待拍，剩一条带推荐，可用

    # ---- 页面整体 ----
    def test_whole_page_script_parses(self):
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        bodies = re.findall(r"<script[^>]*>(.*?)</script>", ui.JS, re.S)
        self.assertTrue(bodies)
        for body in bodies:
            r = subprocess.run([NODE, "--check", "-"], input=body, capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_other_keydown_listener_takes_cmd_enter(self):
        from tower_app.features.web.chat.keyboard_bindings import RUNTIME
        subprocess.run(['node', '-e', '''
const window={navigator:{platform:'MacIntel'}},self={},top=self;
function addEventListener(){}
''' + RUNTIME + '''
const assert=require('node:assert/strict'),keys=window.towerKeys;
assert.deepEqual(keys.rows.filter(row=>keys.bindings(row).includes('M+Enter')).map(row=>row.id),['accept']);
assert.equal(keys.action({key:'Enter',metaKey:true}),'accept');
assert.equal(keys.action({key:'Enter',ctrlKey:true}),undefined);
'''], check=True)

    def test_css_rules_for_new_card(self):
        css = aw.AWBTN_CSS
        for needle in (".aw:has(>.awfold){flex-direction:row", ".awall", ".awnone", "button.rec[data-hint]::after",
                       "@media(max-width:600px),(pointer:coarse){.aw .awbtn-controls button,.aw .awall,.aw .awfold{min-height:40px}"):
            self.assertIn(needle, css)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,6}\b")  # 不硬编码颜色


if __name__ == "__main__":
    unittest.main()
