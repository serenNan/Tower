"""右栏「任务」卡：只读渲染；key 解析与存储规则见 test_goal_store。"""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from tower_plugins.task_list import goal_store as gs
from tower_plugins.task_list import mirror_goal_card as card
from tests.recap_html import without_recap

LINE = {"id": 7, "created": "2026-11-19T10:00", "state": "working", "pane": "w1:p1"}


class GoalCardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": os.path.join(tmp.name, "g")})
        env.start()
        self.addCleanup(env.stop)
        self.key = gs.line_key(LINE)

    def fill(self, key=None):
        key = key or self.key
        for t in ("钟表完善", "计时设置", "<b>转义</b>"):
            gs.add(key, t)
        gs.done(key, 1)
        gs.doing(key, 2)
        gs.set_main(key, "把番茄钟做到日常可用")

    def test_four_kinds_and_no_label_text(self):
        self.fill()
        out = without_recap(card.render({"id": "w1:p1"}, LINE))
        self.assertIn('class="gm"', out)
        for cls in ("dn", "ing", "td"):
            self.assertIn(f'class="{cls}" title', out)
        self.assertIn("<h4>任务</h4>", out)
        for label in ("终极目标：", "现状", "建议下一步", "阶段", "/3", "2026"):
            self.assertNotIn(label, out)
        self.assertIn('title="终极目标"', out)  # 终极目标行不可点，提示不变
        for tip in ("已完成", "进行中", "未完成"):
            self.assertIn(f'title="{tip} · 点一下放进输入框"', out)
        self.assertLess(out.index("gm"), out.index('class="gl"'))
        self.assertNotIn("<b>转义</b>", out)

    def test_waiting_on_user_and_on_others_look_different(self):
        for t in ("彩虹 280000001", "没note", "挑颜色", "老会话"):
            gs.add(self.key, t)
        gs.waiting(self.key, 1, "已问客户", "other")
        gs.waiting(self.key, 2)
        gs.waiting(self.key, 3, "看效果图", "user")
        gs.waiting(self.key, 4, "等用户拍")
        out = card.render({"id": "w1:p1"}, LINE)
        self.assertEqual(out.count('<li class="wt" title="等别人 · 点一下放进输入框">'), 2)
        self.assertIn('<span>彩虹 280000001</span><em>等别人 · 已问客户</em>', out)
        self.assertIn('<span>没note</span><em>等别人</em>', out)
        self.assertEqual(out.count('<li class="wt wu" title="等你操作 · 点一下放进输入框">'), 2)
        self.assertIn('<span>挑颜色</span><em>等你操作 · 看效果图</em>', out)
        self.assertIn('<span>老会话</span><em>等你操作 · 等用户拍</em>', out)
        self.assertIn(".gc .wt.wu{color:var(--ask)}", card.CSS)
        self.assertRegex(card.CSS, r"\.gc \.wt\{[^}]*var\(--oth\)")
        self.assertNotRegex(card.CSS, r"\.wt\{[^}]*#[0-9a-fA-F]{3,6}")

    def test_known_agent_prefix_shows_icon_below_text_and_clean_text(self):
        long = "很长的任务标题" * 6
        gs.add(self.key, "【DS · te-icon-pi】修图标")
        gs.add(self.key, f"【DS · te-icon-pi】{long}")
        gs.add(self.key, "普通任务")
        gs.waiting(self.key, 1, "已问客户")
        out = without_recap(card.render({"id": "w1:p1"}, LINE))
        self.assertIn('<span class="gtx"><span class="gtb">修图标</span><span class="gmeta"><i class="dot" data-k="pi" role="img" aria-label="pi"></i><span class="gname">te-icon-pi</span></span></span>', out)
        self.assertRegex(out, r'<span class="gtx"><span class="gtb">很长的任务标题[^<]*</span><span class="gmeta"><i class="dot" data-k="pi"')
        self.assertIn('<span>普通任务</span></li>', out)
        self.assertIn('<em>等别人 · 已问客户</em>', out)
        self.assertNotIn("aria-hidden", out)
        self.assertNotIn('aria-label="修图标"', out)
        self.assertNotIn("DS · te-icon-pi", out)
        self.assertNotIn("<a", out)
        self.assertRegex(card.CSS, r"\.gc \.gl li\{display:flex;gap:6px;")
        self.assertNotRegex(card.CSS, r"\.gc \.gl li\{[^}]*flex-wrap:wrap")
        self.assertRegex(card.CSS, r"\.gc \.gl \.gtx\{[^}]*display:flex;flex-direction:column;flex:1;min-width:0")
        self.assertRegex(card.CSS, r"\.gc \.gl \.gtx>\.gmeta\{[^}]*display:flex[^}]*align-items:center[^}]*min-width:0")
        self.assertRegex(card.CSS, r"\.gc \.gl \.gmeta>\.dot\[data-k\]\{[^}]*display:block[^}]*width:1em;height:1em[^}]*background-color:currentColor[^}]*transition:none")
        self.assertNotRegex(card.CSS, r"\.gc \.gl \.dot\[data-k\]\{[^}]*margin-left:auto")
        self.assertRegex(card.CSS, r"\.gc \.gl \.gname\{[^}]*font-size:var\(--fz-xs\)[^}]*color:var\(--mute\)[^}]*min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap")
        self.assertNotRegex(card.CSS, r"\.gname\{[^}]*#[0-9a-fA-F]{3,6}")
        # 点名称 / 图标 / 整行都只取正文 span，不带名称；不跳转
        self.assertIn('li.querySelector(".gtb")', card.JS)
        self.assertNotIn('(li.querySelector("span")||li)', card.JS)
        self.assertNotIn("location", card.JS)
        self.assertNotIn("href", card.JS)

    def test_assignee_snapshot_draws_second_line_without_old_prefix(self):
        g = {"title": "修图标", "assignee": {"pane": "w1:p2", "name": "te-owner-card-pi", "kind": "pi"}}
        out = card._item(g)
        self.assertIn('<span class="gtx"><span class="gtb">修图标</span><span class="gmeta"><i class="dot" data-k="pi" role="img" aria-label="pi"></i><span class="gname">te-owner-card-pi</span></span></span>', out)
        self.assertNotIn("w1:p2", out)

    def test_assignee_snapshot_prefers_snapshot_and_strips_legacy_prefix(self):
        g = {"title": "【DS · 旧名字】修图标", "assignee": {"pane": "w1:p2", "name": "te-codex", "kind": "codex"}}
        out = card._item(g)
        self.assertIn('<span class="gtb">修图标</span>', out)
        self.assertIn('data-k="codex"', out)
        self.assertIn('<span class="gname">te-codex</span>', out)
        self.assertNotIn("旧名字", out)
        self.assertNotIn("DS ·", out)

    def test_assignee_snapshot_supports_all_five_kinds_and_escapes(self):
        for kind in ("pi", "codex", "claude", "opencode", "agy"):
            out = card._item({"title": "正文", "assignee": {"pane": "w1:p2", "name": '<i>&"', "kind": kind}})
            self.assertIn(f'data-k="{kind}" role="img" aria-label="{kind}"', out)
            self.assertIn('<span class="gname">&lt;i&gt;&amp;&quot;</span>', out)
            self.assertNotIn("<i>&", out)

    def test_invalid_assignee_snapshot_falls_back_to_legacy_title(self):
        for bad in ({"kind": "shell", "name": "x", "pane": "p"},
                    {"kind": ["pi"], "name": "x", "pane": "p"},
                    {"kind": {"x": 1}, "name": "x", "pane": "p"},
                    {"kind": "pi", "name": "", "pane": "p"},
                    {"kind": "pi", "name": ["x"], "pane": "p"},
                    {"kind": "pi", "name": "x"},
                    {"kind": "pi", "name": "x", "pane": ""},
                    {"kind": "pi", "name": "x", "pane": "   "},
                    {"kind": "pi", "name": "x", "pane": ["p"]},
                    "不是字典", None):
            out = card._item({"title": "【DS · 老名字】旧正文", "assignee": bad})
            self.assertIn('<span class="gtb">旧正文</span>', out)
            self.assertIn('data-k="pi"', out)
            self.assertIn('<span class="gname">老名字</span>', out)

    def test_render_uses_assignee_from_goal_dict(self):
        got = {"updated": "2026-12-20T02:00", "main": "", "goals": [
            {"title": "【Claude · 旧】正文", "done_at": None, "doing": False, "waiting": False, "wait_note": "",
             "assignee": {"pane": "w1:p2", "name": "新名字", "kind": "pi"}}]}
        with patch.object(card, "_read", return_value=got):
            out = without_recap(card.render({"id": "w1:p1"}, LINE))
        self.assertIn('<span class="gtb">正文</span>', out)
        self.assertIn('data-k="pi"', out)
        self.assertIn('<span class="gname">新名字</span>', out)
        self.assertNotIn("旧", out)

    def test_agent_name_and_body_are_escaped(self):
        gs.add(self.key, '【DS · <i>x</i>&"】<b>转义</b>')
        out = without_recap(card.render({"id": "w1:p1"}, LINE))
        self.assertIn('<span class="gtb">&lt;b&gt;转义&lt;/b&gt;</span>', out)
        self.assertIn('<span class="gname">&lt;i&gt;x&lt;/i&gt;&amp;&quot;</span>', out)
        self.assertNotIn("<i>x</i>", out)
        self.assertNotIn("<b>转义</b>", out)

    def test_click_name_icon_and_row_only_quote_body(self):
        import json
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        script = r'''
var added=[];
function pdAddTask(x){added.push(x)}
var t={isConnected:true,disabled:false};
var listeners={};
var window={getSelection:function(){return null}};
var mounts=[],hooks=[];function $(id){return null}function rail(){}
var document={addEventListener:function(k,f){listeners[k]=(listeners[k]||[]).concat(f)}};
function click(target,row){listeners.click.forEach(function(f){f({target:{closest:function(s){return s===".gc .gl li"?row:null},classList:{contains:function(){return false}}},preventDefault:function(){},key:""})})}
'''
        calls = r'''
var body={textContent:"修图标"};
var name={textContent:"te-icon-pi"};
var icon={};
var li={querySelector:function(s){if(s===".gtb")return body;if(s==="span")return {textContent:"修图标te-icon-pi"};return null}};
click(name,li);click(icon,li);click(li,li);
console.log(JSON.stringify({added:added}));
'''
        r = subprocess.run([node, "-e", script + "\n" + card.JS + "\n" + calls], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["added"], ["修图标", "修图标", "修图标"])

    def test_unknown_or_plain_title_unchanged(self):
        gs.add(self.key, "【别的 · x】原样")
        gs.add(self.key, "【DS · te-icon-pi】")
        out = without_recap(card.render({"id": "w1:p1"}, LINE))
        self.assertIn("<span>【别的 · x】原样</span>", out)
        self.assertIn("<span>【DS · te-icon-pi】</span>", out)
        self.assertNotIn('data-k="pi"', out)

    def test_unwritten_lines_are_hidden(self):
        gs.add(self.key, "只有清单")
        out = card.render({"id": "w1:p1"}, LINE)
        self.assertNotIn('class="gm"', out)

    def test_nothing_written_shows_empty_hint(self):
        self.assertIn("还没列任务", card.render({"id": "w1:p1"}, LINE))
        self.assertIn("还没列任务", card.render({"id": "w1:p1", "sid": "s1"}, None))

    def test_session_id_fallback_and_line_key_priority(self):
        gs.add("s1", "会话那份")
        self.assertIn("会话那份", card.render({"id": "x", "sid": "s1"}, LINE))  # 线上没有 -> 回落会话
        gs.add(self.key, "线上那份")
        out = card.render({"id": "x", "sid": "s1"}, LINE)
        self.assertIn("线上那份", out)
        self.assertNotIn("会话那份", out)

    def test_bad_sid_does_not_crash(self):
        self.assertIn("还没列任务", card.render({"id": "x", "sid": "../bad"}, None))

    def test_box_wraps_template(self):
        self.assertEqual(card.box(""), '<template id="goalbox"></template>')
        self.assertIn("<h4>", card.box("<h4>x</h4>"))


class RenderRobustnessTest(GoalCardTest):
    """坏文件 / 台账读失败 / 异常都不能让卡片抛出去拖垮 feed；找线跟 MCP 同一套（pane 或 session）。"""

    def put_raw(self, key, payload):
        d = gs.goals_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{key}.json").write_text(payload, encoding="utf-8")

    def test_bad_goal_file_renders_without_raising(self):
        import json
        self.put_raw(self.key, json.dumps({"updated": "x", "main": ["不是字符串"], "goals": [None, 3, {"title": 1}, {"title": "好"}]}))
        out = card.render({"id": "w1:p1"}, LINE)
        self.assertIn("好", out)
        self.assertIn("<h4>任务</h4>", out)
        self.assertNotIn("Traceback", out)

    def test_any_exception_inside_card_gives_empty_string(self):
        with patch.object(card, "_card", side_effect=RuntimeError("boom")), redirect_stderr(io.StringIO()):
            self.assertEqual(card.render({"id": "w1:p1"}, LINE), "")

    def test_render_error_is_logged_once_per_window(self):
        card._LOGGED.clear()
        err = io.StringIO()
        with patch.object(card, "_card", side_effect=RuntimeError("boom")), redirect_stderr(err), \
                patch.object(card.time, "monotonic", side_effect=[1000.0, 1001.0, 1002.0, 1003.0, 1000.0 + card.LOG_EVERY + 5]):
            for _ in range(3):
                card.render({"id": "w1:p1"}, LINE)                      # 同一错误短时间连刷只记一行
            first = err.getvalue().splitlines()
            with patch.object(card, "_card", side_effect=KeyError("别的错")):
                card.render({"id": "w1:p1"}, LINE)                      # 换一种错照记
            card.render({"id": "w1:p1"}, LINE)                          # 限频窗口过了，KeyError 再记一次
        lines = err.getvalue().splitlines()
        self.assertEqual(len(first), 1)
        self.assertIn("[goal]", first[0])
        self.assertIn("RuntimeError", first[0])
        self.assertIn("boom", first[0])
        self.assertEqual(len(lines), 3)

    def test_find_line_fallback_by_pane_when_caller_has_no_line(self):
        import json
        tasks = os.path.join(os.path.dirname(os.environ["TOWER_GOALS_DIR"]), "tasks.json")
        open(tasks, "w", encoding="utf-8").write(json.dumps({"tasks": [{**LINE, "session": "s9"}]}))
        with patch.dict(os.environ, {"TOWER_TASKS_FILE": tasks}):
            gs.add(self.key, "线上的一件")
            self.assertIn("线上的一件", card.render({"id": "w1:p1"}, None))          # 按 pane 对上
            self.assertIn("线上的一件", card.render({"id": "other", "sid": "s9"}, None))  # 按 session 对上（跟 MCP 一致）

    def test_unreadable_ledger_falls_back_to_session_file(self):
        tasks = os.path.join(os.path.dirname(os.environ["TOWER_GOALS_DIR"]), "tasks.json")
        open(tasks, "w", encoding="utf-8").write("{ 坏的")
        with patch.dict(os.environ, {"TOWER_TASKS_FILE": tasks}):
            gs.add("s1", "会话那份")
            self.assertIn("会话那份", card.render({"id": "x", "sid": "s1"}, None))


class RailLayoutTest(unittest.TestCase):
    """右栏上下各半：上半 Git 面板、下半任务卡（右下角），各自内部滚动、互不挤占。"""

    def diff_js(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
        import tower_app.features.web.chat.mirror_ui_diff as diff
        return diff.DIFF_JS

    def test_rail_is_stacked_sections_with_goal_card_inside(self):
        js = self.diff_js()
        self.assertIn("var s=secHtml()", js)
        self.assertNotIn("rhalf rtop", js)
        from tower_app.features.web.chat.mirror_ui_railsec import RAILSEC_JS
        self.assertIn('g=typeof GOALH==="string"?GOALH:"";return{', RAILSEC_JS)
        self.assertIn('goals:cr||g?(cr+g):""', RAILSEC_JS)  # 任务卡原样放进「任务」分区
        self.assertNotIn("<h4>任务", js)  # 旧「任务 x/y」卡已删

    def test_task_rows_are_clickable_and_goal_line_is_not(self):
        css, js = card.CSS, card.JS
        self.assertRegex(css, r"\.gc \.gl li\{[^}]*cursor:pointer")
        # 卡片底是 --card，深色下 --sunk 与它同色看不出；悬停/按下用仓库已有的 fg 混色写法（同番茄钟弹层按钮 hover），按下比悬停再深一档
        self.assertIn(".gc .gl li:hover{background:color-mix(in srgb,var(--fg) 10%,var(--card))}", css)
        self.assertIn(".gc .gl li:active{background:color-mix(in srgb,var(--fg) 18%,var(--card))}", css)
        self.assertNotIn(".gc .gm{cursor", css)  # 终极目标那行不可点
        self.assertIn('closest(".gc .gl li")', js)
        self.assertIn("pdAddTask(", js)

    def test_waiting_title_stays_beside_its_dot(self):
        """等待中的行要换行放那句「在等谁」：标题占满剩余宽度，别因为字长整块掉到圆点下面。"""
        self.assertIn(".gc .gl .wt>span{flex:1 1 0;min-width:0}", card.CSS)

    def test_css_halves_equal_height_and_scroll_inside(self):
        from tower_app.features.web.chat.mirror_ui_railsec import RAILSEC_CSS as css
        self.assertIn(".rail>.rhalf{min-height:120px;overflow-y:auto", css)  # Codex 内容区
        self.assertNotIn(".rtop", css)
        self.assertIn(".rail,.rail[hidden]{display:flex;flex-direction:column", css)
        self.assertNotIn("max-height", css)
        self.assertEqual(css.count("@media (min-width:1100px) and (orientation:landscape)"), 1)
