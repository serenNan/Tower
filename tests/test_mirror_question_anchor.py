"""提问锚点：用户选定的那一问按会话存、刷新/热切能找回、未载入时翻历史找回；
背景同步（轮询/滚动）只挪「当前位置」不覆盖「已选定」。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.home.mirror_ui_jump import JUMP_JS  # noqa: E402
from tests.test_mirror_ui_jump import SETUP  # noqa: E402

NODE = shutil.which("node")

# SETUP 里已有三层提问（.b me，id 由测试补），这里补 sessionStorage 和 loadUntil 桩
SCENE = r"""
var P="pane";
var _SS={},sessionStorage={getItem:function(k){return k in _SS?_SS[k]:null},
 setItem:function(k,v){_SS[k]=String(v)},removeItem:function(k){delete _SS[k]}};
var LOADS=[],moreOld=true;
function loadUntil(id,done){LOADS.push(id);if(typeof LOAD_OK==="function")LOAD_OK(id,done);else done(null)}
var ids=["q1","q2","q3"];
[].slice.call(c.querySelectorAll(".b.me")).forEach(function(b,i){b.dataset.id=ids[i]});
/* 目录/刻度上真正打上 .sel 的位置（跟返回的下标互相印证） */
function selIdx(){click('[data-q="d"]');var a=[].slice.call(document.querySelectorAll('.qd button'))
var on=a.map(function(b,i){return b.classList.contains('sel')?i:-1}).filter(function(i){return i>=0});qshut();return on}
"""


@unittest.skipUnless(NODE, "没有 node")
class QuestionAnchorTest(unittest.TestCase):
    def run_js(self, script, scene="", extra=""):
        src = SETUP + SCENE + JUMP_JS + "\n" + extra + "\nmounts.forEach(fn=>fn());\n" + scene + "\n" + script
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_pick_persists_per_session_and_restores_on_remount(self):
        """点目录里第 2 问：按会话存 id；重新挂载（刷新/热切）后仍标着它。"""
        got = self.run_js(r"""
click('[data-q="d"]');
var rows=document.querySelectorAll('.qd button');
click(rows[1]);
var saved=sessionStorage.getItem("tn-qsel-"+P);
qshut();
mounts.forEach(fn=>fn());  // 重新挂载 = 刷新后同一会话
console.log(JSON.stringify({saved:saved,sel:QSEL,marked:qselMark(),sels:selIdx()}));
""")
        self.assertEqual(got["saved"], "q2")
        self.assertEqual(got["sel"], "q2")
        self.assertEqual(got["sels"], [1])  # 只有第 2 条被标上

    def test_pick_marks_rail_tick_and_directory_row(self):
        got = self.run_js(r"""
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[2]);qshut();
click('[data-q="d"]');
var rail=[...document.querySelectorAll('.qrb button')].map(b=>b.classList.contains('sel'));
var dir=[...document.querySelectorAll('.qd button')].map(b=>b.classList.contains('sel'));
console.log(JSON.stringify({rail:rail,dir:dir}));
""")
        self.assertEqual(got["rail"], [False, False, True])
        self.assertEqual(got["dir"], [False, False, True])

    def test_unloaded_pick_is_recovered_by_history(self):
        """选中的问不在本页：按 id 翻历史直到它出现，出现后高亮并跳过去。"""
        got = self.run_js(r"""
console.log(JSON.stringify({loads:LOADS.slice(),sel:QSEL,marked:qselMark(),sels:selIdx()}));
""", extra='sessionStorage.setItem("tn-qsel-"+P,"q-old");\n'
         'QINDEX=[{id:"q-old",text:"老提问",t:"09:00"}].concat([1,2,3].map(i=>({id:"q"+i,text:"提问"+i,t:"12:00"})));\n'
         'function LOAD_OK(id,done){var b=c.insertAdjacentHTML?null:null;var n=c.appendChild(node("DIV",{class:"b me"}));n.dataset.id=id;'
         'n.insertAdjacentHTML("beforeend","<div class=\\"in\\">找回的老提问</div>");done(n)}')
        self.assertIn("q-old", got["loads"])  # 真去翻了历史
        self.assertEqual(len(got["sels"]), 1)  # 只标了一条（找回来的那条）

    def test_pick_gone_after_history_rewrite_falls_back_to_recent(self):
        """历史改写后选中的 id 再也找不回（历史翻到底仍没有）：回退「最近一问」，
        存储里那条 id 不删（它可能只是还没载入）。"""
        got = self.run_js(r"""
QINDEX=[{id:"q-gone",text:"改写前的老问题",t:"08:00"}].concat([1,2,3].map(i=>({id:"q"+i,text:"提问"+i,t:"12:00"})));
qselRecover();  // 全量索引回来后的那一步
console.log(JSON.stringify({loads:LOADS.slice(),sel:QSEL,stored:sessionStorage.getItem("tn-qsel-"+P),
 chip:document.querySelector('.qnav-recent').hidden,sels:selIdx(),recent:qaim().recent,id:qaim().id}));
""", extra='sessionStorage.setItem("tn-qsel-"+P,"q-gone");\n'
         'loadUntil=function(id,done){LOADS.push(id);done(null)};\n'
         'moreOld=false;  // 历史已经翻到底，确认这条真的没了')
        self.assertIn("q-gone", got["loads"])  # 真去翻了历史
        self.assertEqual(got["stored"], "q-gone")  # 不误清存储里那条
        self.assertFalse(got["chip"])  # 「最近」入口也露出来
        self.assertEqual(got["sels"], [])  # 不再假装标着那条
        self.assertTrue(got["recent"])
        self.assertEqual(got["id"], "q3")

    def test_pick_not_confirmed_gone_is_not_dropped(self):
        """历史还没翻到底（moreOld 仍为真）：只能说「还是没找到」，不能当成改写掉了——
        存储不动，也不回退最近一问。"""
        got = self.run_js(r"""
QINDEX=[{id:"q-gone",text:"改写前的老问题",t:"08:00"}].concat([1,2,3].map(i=>({id:"q"+i,text:"提问"+i,t:"12:00"})));
qselRecover();  // 全量索引回来后的那一步
console.log(JSON.stringify({sel:QSEL,stored:sessionStorage.getItem("tn-qsel-"+P),
 recent:qaim().recent,id:qaim().id,
 chip:document.querySelector('.qnav-recent').hidden}));
""", extra='sessionStorage.setItem("tn-qsel-"+P,"q-gone");\n'
         'loadUntil=function(id,done){LOADS.push(id);done(null)};\n'
         'moreOld=true;  // 还有更早的历史没翻')
        self.assertEqual(got["sel"], "q-gone")
        self.assertFalse(got["recent"])
        self.assertEqual(got["id"], "q-gone")
        self.assertTrue(got["chip"])  # 没确认掉，就不露「最近」入口

    def test_poll_and_scroll_do_not_override_the_pick(self):
        """已选定第 2 问：滚动到第 3 问、来一次长轮询，选定不动，只是「当前位置」跟着走。"""
        got = self.run_js(r"""
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[1]);qshut();
[].slice.call(c.querySelectorAll('.b.me'))[2].top=0;fire('scroll',c);tick(180);
hooks.forEach(f=>f());
console.log(JSON.stringify({sel:QSEL,marked:qselMark(),sels:selIdx(),recent:qaim().recent}));
""")
        self.assertEqual(got["sel"], "q2")
        self.assertEqual(got["sels"], [1])  # 还是第 2 问，没被滚动/轮询挪走
        self.assertFalse(got["recent"])  # 选过就不再用「最近一问」兜底

    def test_recent_question_is_a_one_click_target_when_nothing_picked(self):
        """没手选：nav 上有「最近」一键目标，指到本页最后一条本人提问；点了就落成选定。"""
        got = self.run_js(r"""
var chip=document.querySelector('.qnav-recent');
var before={hidden:chip.hidden,aim:qaim().id,recent:qaim().recent};
click(chip);
console.log(JSON.stringify({before:before,after:{sel:QSEL,marked:qselMark(),sels:selIdx(),
 hidden:document.querySelector('.qnav-recent').hidden,scrolls:scrolls}}));
""")
        self.assertFalse(got["before"]["hidden"])
        self.assertEqual(got["before"]["aim"], "q3")
        self.assertTrue(got["before"]["recent"])
        self.assertEqual(got["after"]["sel"], "q3")
        self.assertEqual(got["after"]["sels"], [2])  # 最后一条（最近一问）被标上
        self.assertTrue(got["after"]["hidden"])  # 选过就不再显示兜底入口

    def test_history_navigation_has_no_persistent_jump_bar(self):
        got = self.run_js(r"""
var counts=[document.querySelectorAll('.qpin').length];
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[1]);
hooks.forEach(f=>f());counts.push(document.querySelectorAll('.qpin').length);
mounts.forEach(f=>f());counts.push(document.querySelectorAll('.qpin').length);
console.log(JSON.stringify({counts:counts,sel:QSEL,sels:selIdx()}));
""")
        self.assertEqual(got, {"counts": [0, 0, 0], "sel": "q2", "sels": [1]})


# 会话切换：A 有 5 问，点第 3 问后切 B、再切回 A。切回不能恢复旧选中、不能自动翻历史跳回旧问
# （自动跳转都记在 scrolls 里，切前清空、切后应为空），挂载贴底与后续手点照常。
SWITCH = r"""
var ASK=["q1","q2","q3","q4","q5"];
function switchTo(pid,ids){
 P=pid;
 var old=document.querySelector('.cw');if(old)old.remove();
 var wrap=document.querySelector('.main').appendChild(node("DIV",{class:"cw"}));
 c=wrap.appendChild(node("DIV",{class:"chat",id:"chat"}));
 c.clientHeight=600;c.scrollHeight=9000;
 (ids||ASK).forEach(function(id,i){var b=c.appendChild(node("DIV",{class:"b me","data-t":"12:0"+i}));
  b.top=[-120,-60,0,120,220][ASK.indexOf(id)];b.dataset.id=id;
  b.appendChild(node("DIV",{class:"in"})).textContent="提问"+id});
 mounts.forEach(function(f){f()});
 return c;
}
function evidence(){
 return {sel:QSEL,stored:sessionStorage.getItem("tn-qsel-"+P)||null,
  sels:selIdx(),recent:qaim().recent,aim:qaim().id,loads:LOADS.slice(),scrolls:scrolls.slice()};
}
"""


@unittest.skipUnless(NODE, "没有 node")
class QuestionAnchorSessionSwitchTest(unittest.TestCase):
    def run_js(self, script, extra=""):
        src = (SETUP + SCENE + SWITCH + JUMP_JS + "\n" + extra +
               '\nswitchTo("pane");\n' + script)
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def pick_third_and_switch_back(self, back_ids=None, extra=""):
        back = 'switchTo("pane",%s);' % (json.dumps(back_ids) if back_ids else "")
        return self.run_js(r"""
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[2]);qshut();
scrolls.length=0;LOADS.length=0;
var aPicked={sel:QSEL,stored:sessionStorage.getItem("tn-qsel-"+P)};
switchTo("pane-b");
var bAfter=evidence();
""" + back + r"""
var aBack=evidence();
console.log(JSON.stringify({aPicked:aPicked,bAfter:bAfter,aBack:aBack}));
""", extra)

    def test_switch_away_and_back_does_not_restore_stale_pick(self):
        """第 3 问已加载：切走再切回，不恢复旧选中、不自动跳过去。"""
        got = self.pick_third_and_switch_back()
        self.assertEqual(got["aPicked"]["sel"], "q3")
        self.assertEqual(got["aPicked"]["stored"], "q3")
        self.assertIsNone(got["bAfter"]["stored"])
        self.assertIsNone(got["aBack"]["stored"])
        self.assertEqual(got["aBack"]["sel"], "")
        self.assertEqual(got["aBack"]["sels"], [])
        self.assertTrue(got["aBack"]["recent"])
        self.assertEqual(got["aBack"]["aim"], "q5")
        self.assertEqual(got["aBack"]["scrolls"], [])
        self.assertEqual(got["aBack"]["loads"], [])

    def test_switch_back_when_pick_not_on_page_does_not_chase_it(self):
        """第 3 问切回时不在首屏（只留第 4、5 问，它在 QINDEX 里）：不能抓 id 翻历史，贴底照常。"""
        got = self.pick_third_and_switch_back(
            back_ids=["q4", "q5"],
            extra='QINDEX=[{id:"q1",text:"提问1",t:"12:00"},{id:"q2",text:"提问2",t:"12:00"},'
                  '{id:"q3",text:"提问3",t:"12:00"},{id:"q4",text:"提问4",t:"12:00"},'
                  '{id:"q5",text:"提问5",t:"12:00"}];\n')
        self.assertIsNone(got["aBack"]["stored"])
        self.assertEqual(got["aBack"]["sel"], "")
        self.assertEqual(got["aBack"]["sels"], [])
        self.assertEqual(got["aBack"]["loads"], [])
        self.assertEqual(got["aBack"]["scrolls"], [])
        self.assertEqual(got["aBack"]["aim"], "q5")

    def test_second_remount_in_same_session_does_not_bring_pick_back(self):
        """切回 A 后异步恢复 + 同一 P 二次重绘都不能捡回旧选择；之后手点第二项（q5）照常。"""
        got = self.run_js(r"""
QINDEX=[{id:"q1",text:"提问1",t:"12:00"},{id:"q2",text:"提问2",t:"12:00"},
 {id:"q3",text:"提问3",t:"12:00"},{id:"q4",text:"提问4",t:"12:00"},
 {id:"q5",text:"提问5",t:"12:00"}];
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[2]);qshut();
scrolls.length=0;LOADS.length=0;
switchTo("pane-b");switchTo("pane",["q4","q5"]);
qselRecover();
mounts.forEach(function(f){f()});
var again=evidence();
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[1]);qshut();
console.log(JSON.stringify({again:again,sel:QSEL,stored:sessionStorage.getItem("tn-qsel-"+P),sels:selIdx()}));
""", 'function LOAD_OK(id,done){var n=c.appendChild(node("DIV",{class:"b me"}));n.dataset.id=id;done(n)}\n')
        self.assertIsNone(got["again"]["stored"])
        self.assertEqual(got["again"]["sel"], "")
        self.assertEqual(got["again"]["sels"], [])
        self.assertEqual(got["again"]["loads"], [])
        self.assertEqual(got["again"]["scrolls"], [])
        self.assertEqual(got["sel"], "q5")
        self.assertEqual(got["stored"], "q5")
        self.assertEqual(got["sels"], [1])

    def test_same_session_scroll_keeps_pick(self):
        """同一会话里滚动不算换会话：已选的第 3 问不被清掉，只改「当前位置」。"""
        got = self.run_js(r"""
click('[data-q="d"]');click(document.querySelectorAll('.qd button')[2]);qshut();
scrolls.length=0;
[].slice.call(c.querySelectorAll('.b.me'))[4].top=0;fire('scroll',c);tick(180);
console.log(JSON.stringify({sel:QSEL,stored:sessionStorage.getItem("tn-qsel-"+P),
 sels:selIdx(),scrolls:scrolls.length,recent:qaim().recent}));
""")
        self.assertEqual(got["sel"], "q3")
        self.assertEqual(got["stored"], "q3")
        self.assertEqual(got["sels"], [2])
        self.assertEqual(got["scrolls"], 0)
        self.assertFalse(got["recent"])
