"""右栏 / 窄屏任务面板复用 feed.plan：清单进度与 goal 阶段任务合成一张卡。
纯渲染用例（服务端 HTML）+ 前端折叠/不串会话的假 DOM 用例 + 整页脚本守卫。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.task_list import goal_store as gs  # noqa: E402
from tower_plugins.task_list import mirror_goal_card as card  # noqa: E402
from tests import jsguard  # noqa: E402
from tests.recap_html import without_recap  # noqa: E402

NODE = shutil.which("node")


def run_sheet(script):
    """跑 mirror_goal_sheet 的 JS（假 $/document/mounts/hooks）：只验窄屏徽标这类纯前端判定。"""
    from tower_plugins.task_list import mirror_goal_sheet as sheet
    stub = r"""
var E={gbtn:{hidden:true},gsn:{hidden:true,textContent:""},gsbody:{dataset:{},innerHTML:""}};
function $(id){return E[id]||null}
var document={body:{classList:{add:function(){},remove:function(){},toggle:function(){},contains:function(){return false}}},
 addEventListener:function(){},querySelector:function(){return null}};
var window={getSelection:function(){return null}};
var mounts=[],hooks=[],GOALH="";
"""
    r = subprocess.run([NODE, "-e", stub + sheet.JS + "\n" + script], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)
LINE = {"id": 7, "created": "2026-12-08T10:00", "state": "working", "pane": "w1:p1"}
PLAN = {"todo": {"items": [
    {"status": "completed", "text": "读任务书", "activeForm": "", "owner": ""},
    {"status": "completed", "text": "写红测试", "activeForm": "", "owner": ""},
    {"status": "in_progress", "text": "实现右栏进度", "activeForm": "实现右栏进度", "owner": ""},
    {"status": "pending", "text": "跑回归", "activeForm": "", "owner": ""},
], "done": 2, "total": 4, "cur": "实现右栏进度"}, "act": {"k": "正在编辑", "v": "a.py"}, "owners": {}}
ACT_ONLY = {"todo": None, "act": {"k": "正在执行命令", "v": "npm test"}, "owners": {}}
EMPTY = {"todo": None, "act": None, "owners": {}}


class GoalProgressTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": os.path.join(tmp.name, "g")})
        env.start()
        self.addCleanup(env.stop)
        self.key = gs.line_key(LINE)

    def test_checklist_with_count_and_current_step(self):
        out = card.render({"id": "w1:p1"}, LINE, PLAN)
        self.assertIn("完成 2/4", out)
        self.assertIn("正在：实现右栏进度", out)
        for status in ("completed", "in_progress", "pending"):
            self.assertIn(f'class="ri {status}"', out)
        self.assertIn("实现右栏进度", out)
        self.assertNotIn("还没列任务", out)  # 有清单就不出空态

    def test_checklist_rows_escaped(self):
        plan = {"todo": {"items": [{"status": "pending", "text": "<b>x</b>", "activeForm": ""}],
                         "done": 0, "total": 1, "cur": ""}, "act": None, "owners": {}}
        out = card.render({"id": "w1:p1"}, LINE, plan)
        self.assertNotIn("<b>x</b>", out)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", out)

    def test_activity_only_when_no_checklist(self):
        out = card.render({"id": "w1:p1"}, LINE, ACT_ONLY)
        self.assertIn("正在执行命令", out)
        self.assertIn("npm test", out)
        self.assertNotIn('<div class="ri', out)
        self.assertNotIn("还没列任务", out)

    def test_nothing_at_all_keeps_empty_state(self):
        self.assertIn("还没列任务", card.render({"id": "w1:p1"}, LINE, EMPTY))
        self.assertIn("还没列任务", card.render({"id": "w1:p1"}, LINE))

    def test_partial_checklist_never_guesses_a_denominator(self):
        """todo.partial = 只回放出了最近几步，分母不可信：写「部分步骤」，不写 /N。"""
        plan = {"todo": {"items": [{"status": "completed", "text": "改一下"}, {"status": "in_progress", "text": "跑测试", "activeForm": "跑测试"}],
                         "done": 1, "total": 2, "cur": "跑测试", "partial": True}, "act": None, "owners": {}}
        out = card.render({"id": "w1:p1"}, LINE, plan)
        self.assertIn("部分步骤", out)
        self.assertIn("完成 1", out)
        self.assertNotIn("/2", out)  # 别把 2 当全量分母
        self.assertIn("正在：跑测试", out)

    def test_cur_alone_still_gives_a_line(self):
        """没清单条目、没动作，但 plan.todo.cur 有字：就用它给一行，别退回「还没列任务」。"""
        out = card.render({"id": "w1:p1"}, LINE, {"todo": {"items": [], "done": 0, "total": 0, "cur": "整理结论"}, "act": None, "owners": {}})
        self.assertIn("整理结论", out)
        self.assertNotIn("还没列任务", out)

    def test_act_value_alone_still_gives_a_line(self):
        """只有 act.v（没有 act.k）也要出字。"""
        out = card.render({"id": "w1:p1"}, LINE, {"todo": None, "act": {"k": "", "v": "npm test"}, "owners": {}})
        self.assertIn("npm test", out)
        self.assertNotIn("还没列任务", out)

    def test_status_and_next_show_as_current_state_not_as_done(self):
        """没条目、也不在做，但有「现状/下一步」：按现状/下一步标出来，不充作已执行、不回退空态。"""
        plan = {"todo": {"items": [], "done": 0, "total": 0, "cur": "", "status": "在等 CI 回包",
                         "next": "CI 绿了发部署台"}, "act": None, "owners": {}}
        out = card.render({"id": "w1:p1"}, LINE, plan)
        self.assertIn("现状", out)
        self.assertIn("在等 CI 回包", out)
        self.assertIn("下一步", out)
        self.assertIn("CI 绿了发部署台", out)
        self.assertNotIn("还没列任务", out)
        self.assertNotIn('class="ri', out)  # 不是清单条目，不画成待办项
        self.assertNotIn("完成 ", out)  # 没说完成了几件

    def test_action_line_survives_next_to_status_and_next(self):
        """没有条目、没有 cur，但既有当前动作又有现状/下一步：动作行不能被现状两行吞掉，顺序是动作在上、两行在下。"""
        plan = {"todo": {"items": [], "done": 0, "total": 0, "cur": "", "status": "在等 CI",
                         "next": "发部署台"}, "act": {"k": "正在执行命令", "v": "npm test"}, "owners": {}}
        out = without_recap(card.render({"id": "w1:p1"}, LINE, plan))
        self.assertIn("正在执行命令", out)  # 动作还在
        self.assertIn("npm test", out)
        self.assertIn("现状", out)
        self.assertIn("在等 CI", out)
        self.assertIn("下一步", out)
        self.assertLess(out.index("正在执行命令"), out.index("在等 CI"))  # 动作在上
        self.assertNotIn("还没列任务", out)
        self.assertNotIn('class="ri', out)

    def test_act_value_only_next_to_status_and_next(self):
        """动作只有 v 也一样：v 那行要留，下面接现状/下一步。"""
        plan = {"todo": {"items": [], "done": 0, "total": 0, "cur": "", "status": "在等回包"},
                "act": {"k": "", "v": "pytest -q"}, "owners": {}}
        out = card.render({"id": "w1:p1"}, LINE, plan)
        self.assertIn("pytest -q", out)
        self.assertIn("在等回包", out)

    def test_badge_counts_unfinished_rows_with_owner(self):
        """窄屏徽标：带 owner class 的未完成清单项（class="ri pending ow-run"）也要算进去。"""
        got = run_sheet(r"""
GOALH='<div class="rc gc"><h4>任务</h4><div class="gp"><button class="gph"><span class="gptx">完成 1/4</span></button><div class="gpl">'
 +'<div class="ri pending"><span class="tx">a</span></div>'
 +'<div class="ri in_progress ow-run"><span class="tx">b</span></div>'
 +'<div class="ri pending ow-idle"><span class="tx">c</span></div>'
 +'<div class="ri completed"><span class="tx">d</span></div>'
 +'</div></div><ul class="gl"><li class="td"><span>x</span></li><li class="dn"><span>y</span></li></ul></div>';
mounts.forEach(function(f){f()});
console.log(JSON.stringify({n:E.gsn.textContent,hidden:E.gsn.hidden}));
""")
        self.assertEqual(got["n"], 4)  # a + b(带 owner) + c(带 owner) + td
        self.assertFalse(got["hidden"])

    def test_goal_tasks_survive_next_to_checklist(self):
        gs.add(self.key, "阶段一")
        gs.set_main(self.key, "把面板做对")
        out = card.render({"id": "w1:p1"}, LINE, PLAN)
        self.assertIn('class="gm"', out)
        self.assertIn("阶段一", out)
        self.assertIn("完成 2/4", out)

    def test_box_and_sheet_use_the_same_html(self):
        self.assertEqual(card.box(""), '<template id="goalbox"></template>')
        from tower_plugins.task_list import mirror_goal_sheet as sheet
        self.assertIn('id="gsbody"', sheet.sheet())
        self.assertIn('class="gp', sheet.JS)  # 窄屏判定也认进度段

    def test_fold_state_is_per_session_and_default_collapsed(self):
        css, js = card.CSS, card.JS
        self.assertIn("body.gpopen .gc .gpl{display:block}", css)
        self.assertIn(".gc .gpl{display:none", css)
        self.assertIn('"tn-gprog:"+P', js)  # 按会话记展开状态
        self.assertIn("setAttribute(\"aria-expanded\"", js)  # 原生 button 的 aria-expanded 得跟着开关走

    def test_page_script_passes_jsguard(self):
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(ui.JS)[0]), "")
        missing = set(jsguard.undefined_calls(ui.JS)) - {"$", "c", "gap", "down", "hooks", "mounts", "tnCopy", "P"}
        self.assertEqual(missing, set())


HARNESS = r"""
/* 极简假 DOM：只给 goal 卡脚本用得上的那几样（$ / body.classList / 两个 document 事件 / localStorage）。
   验折叠：默认收起、点标题行展开并按会话存、同一份不重画、切会话不串。 */
function CE(cls){var n={className:cls||"",children:[],dataset:{},hidden:false,textContent:"",
 classList:{contains:function(k){return (n.className||"").split(/\s+/).includes(k)},add:function(k){if(!n.classList.contains(k))n.className=(n.className+" "+k).trim()},
  remove:function(k){n.className=(n.className||"").split(/\s+/).filter(function(x){return x!==k}).join(" ")},
  toggle:function(k,on){var b=on===undefined?!n.classList.contains(k):on;if(b)n.classList.add(k);else n.classList.remove(k);return b}},
 count:function(k){return (n.textContent.match(new RegExp(k,"g"))||[]).length}};return n}
var _SS={},sessionStorage={getItem:function(k){return k in _SS?_SS[k]:null},setItem:function(k,v){_SS[k]=String(v)}};
var _LS={},localStorage={getItem:function(k){return k in _LS?_LS[k]:null},setItem:function(k,v){_LS[k]=String(v)}};
var E={goalbox:CE("template"),gb:CE("gbtn"),gsn:CE("gsn")};
var ON={click:[],keydown:[]};
var document={body:CE("body"),getElementById:function(id){return E[id]||null},
 addEventListener:function(k,f){(ON[k]||(ON[k]=[])).push(f)}};
function $(id){return E[id]||null}
var window={getSelection:function(){return null}};
var mounts=[],hooks=[],P="pane",RAILED=0,GOALH="";
function rail(){RAILED++}
function fire(type,target){var e={target:target,key:"",preventDefault:function(){}};(ON[type]||[]).forEach(function(f){f(e)})}
var FS=require("fs");
var out={};
E.goalbox.innerHTML='<div class="rc gc"><h4>任务</h4><div class="gp"><button type="button" class="gph" aria-expanded="false"><span class="gptx">完成 2/4</span><i>›</i></button><div class="gpl">整份清单</div></div></div>';
var gph={className:"gph",classList:CE("gph").classList,attrs:{},setAttribute:function(k,v){this.attrs[k]=String(v)},
 getAttribute:function(k){return this.attrs[k]===undefined?null:this.attrs[k]},
 closest:function(s){return s===".gc .gph"?this:null}};
var gpl={classList:CE("gpl").classList,closest:function(){return null}};
document.querySelectorAll=function(s){return s===".gc .gph"?[gph]:[]};
eval(FS.readFileSync(process.env.GOAL_JS,"utf8"));
mounts.forEach(function(f){f()});
out.mounted={goal:GOALH,rail:RAILED>0,open:document.body.classList.contains("gpopen")};
/* 点标题行展开，再点收起：类名切换、按会话存 */
fire("click",gph);
out.opened={open:document.body.classList.contains("gpopen"),stored:localStorage.getItem("tn-gprog:"+P),aria:gph.getAttribute("aria-expanded")};
fire("click",gph);
out.closed={open:document.body.classList.contains("gpopen"),stored:localStorage.getItem("tn-gprog:"+P),aria:gph.getAttribute("aria-expanded")};
/* 展开状态下重画 HTML（新按钮原生 aria-expanded=false）：重画后要重新标成 true */
fire("click",gph);
hooks.forEach(function(f){f({goals:'<div class="rc gc"><h4>任务</h4><div class="gp"><button type="button" class="gph" aria-expanded="false">x</button><div class="gpl"></div></div></div>'})});
out.repaint={aria:gph.getAttribute("aria-expanded"),open:document.body.classList.contains("gpopen")};
fire("click",gph);
localStorage.setItem("tn-gprog:pane","0");
/* 长轮询推新 goals：同一份不重画；变了照旧重画右栏 */
var before=RAILED;
hooks.forEach(function(f){f({goals:GOALH})});
out.same={railed:RAILED-before};
hooks.forEach(function(f){f({goals:'<div class="rc gc"><h4>任务</h4>新清单</div>'})});
out.changed={html:GOALH,railed:RAILED-before};
/* 切会话（重新 mount）：别的会话开着不影响本会话；本会话自己记的展开要恢复 */
localStorage.setItem("tn-gprog:other","1");P="fresh";mounts.forEach(function(f){f()});
out.switched={open:document.body.classList.contains("gpopen")};
P="pane";localStorage.setItem("tn-gprog:pane","1");mounts.forEach(function(f){f()});
out.restored={open:document.body.classList.contains("gpopen")};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "没有 node")
class GoalProgressBehavior(unittest.TestCase):
    def test_fold_and_poll_behaviour(self):
        import tower_plugins.task_list.mirror_goal_card as gc
        env = dict(os.environ, GOAL_JS=os.path.join(tempfile.gettempdir(), "goal_js.js"))
        with open(env["GOAL_JS"], "w", encoding="utf-8") as f:
            f.write(gc.JS)
        try:
            r = subprocess.run([NODE, "-e", HARNESS], capture_output=True, text=True, timeout=10, env=env)
        finally:
            os.unlink(env["GOAL_JS"])
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertFalse(got["mounted"]["open"])  # 默认收起
        self.assertIn("完成 2/4", got["mounted"]["goal"])
        self.assertTrue(got["opened"]["open"])
        self.assertEqual(got["opened"]["stored"], "1")
        self.assertFalse(got["closed"]["open"])
        self.assertEqual(got["opened"]["aria"], "true")  # 打开时按钮自己也要说开着
        self.assertEqual(got["closed"]["aria"], "false")
        self.assertEqual(got["repaint"], {"aria": "true", "open": True})  # 重画后重新标上
        self.assertEqual(got["same"]["railed"], 0)  # 同一份不重画
        self.assertIn("新清单", got["changed"]["html"])
        self.assertFalse(got["switched"]["open"])  # 别的会话开着，本会话仍收起
        self.assertTrue(got["restored"]["open"])  # 本会话自己记的展开恢复


if __name__ == "__main__":
    unittest.main()
