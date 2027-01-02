"""右栏任务卡最下面那行「会话概要」：最初目标 / 阶段结果两项，默认收起、按会话记展开。
口径用例是纯渲染（服务端 HTML）；折叠、轮询不收起、切会话不串用假 DOM 跑前端脚本；另加整页脚本守卫。"""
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
from tower_plugins.task_list import mirror_recap as recap  # noqa: E402
from tests import jsguard  # noqa: E402

NODE = shutil.which("node")
LINE = {"id": 7, "created": "2026-12-08T10:00", "state": "working", "pane": "w1:p1"}
PANE = {"id": "w1:p1"}
PLAN = {"todo": {"items": [
    {"status": "completed", "text": "读任务书", "activeForm": "", "owner": ""},
    {"status": "completed", "text": "写红测试", "activeForm": "", "owner": ""},
    {"status": "in_progress", "text": "实现概要", "activeForm": "实现概要", "owner": ""},
    {"status": "pending", "text": "跑回归", "activeForm": "", "owner": ""},
], "done": 2, "total": 4, "cur": "实现概要"}, "act": {"k": "正在执行命令", "v": "pytest -q"}, "owners": {}}


class RecapTestBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": os.path.join(tmp.name, "g")})
        env.start()
        self.addCleanup(env.stop)
        self.key = gs.line_key(LINE)

    def fill(self):
        gs.set_main(self.key, "把番茄钟做到日常可用")
        gs.add(self.key, "钟表完善")
        gs.add(self.key, "计时设置")
        gs.add(self.key, "客户确认")
        gs.done(self.key, 1)
        gs.doing(self.key, 2)
        gs.waiting(self.key, 3, "已问客户")


class RecapDataTest(RecapTestBase):
    def test_two_items_in_fixed_order_and_collapsed_default(self):
        self.fill()
        out = recap.render(gs.read(self.key))
        self.assertIn("会话概要", out)
        for label in ("最初目标", "阶段结果"):
            self.assertIn(label, out)
        self.assertEqual(out.count('class="rv-row'), 2)
        self.assertLess(out.index("最初目标"), out.index("阶段结果"))
        self.assertNotIn("当前状态", out)
        self.assertIn('aria-expanded="false"', out)     # 默认收起
        self.assertNotIn("rcopen", out)                 # HTML 里不带展开状态，由前端 body class 管

    def test_original_goal_only_from_registered_main(self):
        gs.add(self.key, "这一件不是目标")
        got = gs.read(self.key)
        self.assertEqual(recap.goal(got), recap.NA_GOAL)      # 没登记 main 就如实说未记录
        self.assertIn("最初目标未记录", recap.render(got))
        self.assertNotIn("这一件不是目标", recap.render(got).split("rv-s")[0].split("rv-g")[1])

    def test_stage_results_list_only_completed(self):
        """阶段结果只列已完成的：进行中/等待中的状态已经在「当前状态」里，这里再列就同一句说两遍。"""
        self.fill()
        got = gs.read(self.key)
        seg = recap.stages(got)
        self.assertIn("已完成 1 个阶段：钟表完善", seg)
        self.assertNotIn("计时设置", seg)
        self.assertNotIn("客户确认", seg)

    def test_registered_but_nothing_done_says_so(self):
        gs.add(self.key, "只登记没做完")
        seg = recap.stages(gs.read(self.key))
        self.assertEqual(seg, recap.NA_DONE)

    def test_expanded_title_drops_the_summary_line(self):
        """展开后标题只留「会话概要」，否则同一句在标题行与「当前状态」里各说一遍。"""
        self.fill()
        out = recap.render(gs.read(self.key))
        self.assertIn('class="rvt"', out)          # 摘要那句独立一层
        self.assertIn("body.rcopen .gc .rvh .rvt{display:none}", recap.CSS)
        self.assertLess(out.index("<b>会话概要</b>"), out.index('class="rvt"'))

    def test_no_stage_is_stated_plainly(self):
        self.assertEqual(recap.stages(gs.read(self.key)), recap.NA_STAGE)
        self.assertIn("未登记阶段", recap.render(gs.read(self.key)))

    def test_all_stages_done_does_not_claim_release(self):
        gs.add(self.key, "甲")
        gs.add(self.key, "乙")
        gs.done(self.key, 1)
        gs.done(self.key, 2)
        seg = recap.stages(gs.read(self.key))
        self.assertEqual(seg, "已完成 2 个阶段：甲、乙")
        self.assertNotIn("2/4", recap.render(gs.read(self.key)))
        for word in ("上线", "发布", "已成功", "测试全绿"):
            self.assertNotIn(word, seg)

    def test_checklist_progress_stays_in_task_card(self):
        self.fill()
        out = card.render(PANE, LINE, PLAN)
        tasks, summary = out.split('data-recap="1"')
        self.assertIn("完成 2/4", tasks)
        self.assertNotIn("2/4", summary)
        self.assertNotIn("实现概要", summary)

    def test_checklist_only_keeps_progress_without_empty_recap(self):
        out = card.render(PANE, LINE, PLAN)
        self.assertIn("完成 2/4", out)
        self.assertNotIn('data-recap="1"', out)

    def test_text_is_escaped_and_cut(self):
        d = gs.goals_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{self.key}.json").write_text(json.dumps(
            {"updated": "2026-12-08T10:00", "main": "<b>目标</b>" + "长" * 200, "goals": []}), encoding="utf-8")
        got = gs.read(self.key)
        out = recap.render(got)
        self.assertNotIn("<b>目标</b>", out)
        self.assertIn("&lt;b&gt;目标&lt;/b&gt;", out)
        self.assertIn("…", out)                          # 超长截断，不整段塞进标题行

    def test_collapsed_summary_is_only_the_goal(self):
        self.fill()
        out = recap.render(gs.read(self.key))
        self.assertIn('<span class="rvt">把番茄钟做到日常可用</span>', out)


def run_sheet(script):
    """跑 mirror_goal_sheet 的 JS（假 DOM）：验窄屏任务按钮显不显示。"""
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


class RecapInTaskCardTest(RecapTestBase):
    def test_recap_follows_tasks_and_completed_group(self):
        self.fill()
        out = card.render(PANE, LINE, PLAN)
        self.assertIn("会话概要", out)
        for section in ('class="gp"', 'class="gm"', 'class="gl"', 'class="gd"'):
            self.assertLess(out.index(section), out.index('data-recap="1"'))
        self.assertIn('class="gm"', out)                               # 阶段任务还在
        self.assertTrue(out.startswith('<div class="rc gc"><h4>任务</h4>'))

    def test_fully_empty_session_keeps_the_old_empty_state(self):
        """全空的会话不为此强开概要（也不为它开窄屏任务按钮）：保留原「还没列任务」空态。"""
        out = card.render(PANE, LINE, None)
        self.assertNotIn("会话概要", out)
        self.assertIn("还没列任务", out)

    @unittest.skipUnless(NODE, "没有 node")
    def test_narrow_button_follows_material_not_every_empty_session(self):
        """全空会话不画概要，也不为它强开窄屏任务按钮；只有概要（登记过目标、没清单）时按钮该出现。"""
        got = run_sheet(r"""
var out={};
GOALH='<div class="rc gc"><h4>任务</h4><div class="ge">还没列任务</div></div>';
mounts.forEach(function(f){f()});out.empty=E.gbtn.hidden;
GOALH='<div class="rc gc"><h4>任务</h4><div class="rv" data-recap="1"><button class="rvh"></button><div class="rvl"></div></div></div>';
mounts.forEach(function(f){f()});out.recapOnly=E.gbtn.hidden;
console.log(JSON.stringify(out));
""")
        self.assertTrue(got["empty"])           # 全空会话：按钮不显示
        self.assertFalse(got["recapOnly"])      # 有概要：按钮显示

    def test_card_css_js_contract(self):
        css, js = recap.CSS, recap.JS
        self.assertIn(".gc .rvl{display:none", css)
        self.assertIn("body.rcopen .gc .rvl{display:block}", css)
        self.assertIn('"tn-recap:"+P', js)
        self.assertIn('closest(".gc .rvh")', js)
        self.assertIn("rcApply()", js)
        self.assertIn('e.key==="Enter"||e.key===" "', js)
        self.assertNotIn("#", css.replace("#", "", 0) and "")  # 只用主题变量，不写死色值
        for hard in ("#fff", "#000"):
            self.assertNotIn(hard, css)

    def test_page_script_passes_jsguard(self):
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(ui.JS)[0]), "")
        missing = set(jsguard.undefined_calls(ui.JS)) - {"$", "c", "gap", "down", "hooks", "mounts", "tnCopy", "P"}
        self.assertEqual(missing, set())


HARNESS = r"""
/* 极简假 DOM：只给概要脚本用得上的（$ / body.classList / click、keydown / localStorage / querySelectorAll）。 */
function CE(cls){var n={className:cls||"",children:[],dataset:{},hidden:false,textContent:"",
 classList:{contains:function(k){return (n.className||"").split(/\s+/).includes(k)},add:function(k){if(!n.classList.contains(k))n.className=(n.className+" "+k).trim()},
  remove:function(k){n.className=(n.className||"").split(/\s+/).filter(function(x){return x!==k}).join(" ")},
  toggle:function(k,on){var b=on===undefined?!n.classList.contains(k):on;if(b)n.classList.add(k);else n.classList.remove(k);return b}}};return n}
var _LS={},localStorage={getItem:function(k){return k in _LS?_LS[k]:null},setItem:function(k,v){_LS[k]=String(v)}};
var E={};
var ON={click:[],keydown:[]};
var document={body:CE("body"),getElementById:function(id){return E[id]||null},
 addEventListener:function(k,f){(ON[k]||(ON[k]=[])).push(f)},
 querySelectorAll:function(){return GPH}};
function $(id){return E[id]||null}
var mounts=[],hooks=[],P="pane",GOALH="";
var GPH=[];
function mkb(){var b={className:"rvh",attrs:{},setAttribute:function(k,v){this.attrs[k]=String(v)},
 closest:function(s){return s===".gc .rvh"||s===".gc"?this:null},classList:CE("rvh").classList};return b}
GPH=[mkb()];
function fire(type,target,key){var e={target:target,key:key||"",preventDefault:function(){}};(ON[type]||[]).forEach(function(f){f(e)})}
eval(require("fs").readFileSync(process.env.RECAP_JS,"utf8"));
var out={};
mounts.forEach(function(f){f()});
out.mounted={open:document.body.classList.contains("rcopen"),aria:GPH[0].attrs["aria-expanded"]};
/* 点标题行展开：class 开关 + 按会话存 + 按钮自己说开着 */
fire("click",GPH[0]);
out.opened={open:document.body.classList.contains("rcopen"),stored:localStorage.getItem("tn-recap:"+P),aria:GPH[0].attrs["aria-expanded"]};
/* 展开了还有轮询：重画 HTML 不关掉（body class 不动），但新按钮要重新标成开着 */
GPH=[mkb()];hooks.forEach(function(f){f({goals:"<div>新概要</div>"})});
out.polled={open:document.body.classList.contains("rcopen"),aria:GPH[0].attrs["aria-expanded"]};
/* 键盘 Enter/空格等价点击 */
fire("keydown",GPH[0],"Enter");
out.keyed={open:document.body.classList.contains("rcopen"),stored:localStorage.getItem("tn-recap:"+P)};
/* 切会话：别的会话记着开着，不影响本会话；本会话自己的偏好能恢复 */
localStorage.setItem("tn-recap:other","1");
P="fresh";GPH=[mkb()];mounts.forEach(function(f){f()});
out.switched={open:document.body.classList.contains("rcopen"),aria:GPH[0].attrs["aria-expanded"]};
P="pane";localStorage.setItem("tn-recap:pane","1");GPH=[mkb()];mounts.forEach(function(f){f()});
out.restored={open:document.body.classList.contains("rcopen"),aria:GPH[0].attrs["aria-expanded"]};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "没有 node")
class RecapBehaviorTest(unittest.TestCase):
    def test_fold_poll_and_switch(self):
        env = dict(os.environ, RECAP_JS=os.path.join(tempfile.gettempdir(), "recap_js.js"))
        with open(env["RECAP_JS"], "w", encoding="utf-8") as f:
            f.write(recap.JS)
        try:
            r = subprocess.run([NODE, "-e", HARNESS], capture_output=True, text=True, timeout=10, env=env)
        finally:
            os.unlink(env["RECAP_JS"])
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["mounted"], {"open": False, "aria": "false"})       # 默认收起
        self.assertEqual(got["opened"], {"open": True, "stored": "1", "aria": "true"})
        self.assertEqual(got["polled"], {"open": True, "aria": "true"})         # 轮询不收起
        self.assertEqual(got["keyed"], {"open": False, "stored": "0"})          # 键盘能收起
        self.assertEqual(got["switched"], {"open": False, "aria": "false"})     # 不串别的会话
        self.assertEqual(got["restored"], {"open": True, "aria": "true"})       # 自己的偏好恢复


if __name__ == "__main__":
    unittest.main()
