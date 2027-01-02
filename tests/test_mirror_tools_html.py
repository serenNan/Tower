"""执行过程摘要：单条和多条统一折叠，异常与待确认优先展示。"""
import html
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_tools_html as th
import tower_app.features.web.chat.mirror_ui_tools as ui
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.chat.mirror_ui_blankfocus import BF_JS


def tool(tid="a", kind="bash", status="ok", **kw):
    return dict(id=tid, kind=kind, status=status, arg="/r/a.py", **kw)


def render(tools, **kw):
    return th.item(("tools", tools, "a", "t", []), **kw)


def summary(h):
    head = re.search(r'<button[^>]*class="tsum"[^>]*>(.*?)</button>', h).group(1)
    return html.unescape(re.sub(r"<[^>]+>", "", head))


class TestToolsHtml(unittest.TestCase):
    def previews(self, markup):
        return [html.unescape(x) for x in re.findall(r'<div class="es output-preview">(.*?)</div>', markup)]

    def test_output_preview_exposes_403_without_opening_details(self):
        out = dict(head=["19:23:34", "si_protocol_failed | SI step1 POST 未确认推进到 step2（HTTP 403）", ""], tail=[], total=3)
        _, markup = render([tool(out=out), tool("r", "read", out=dict(head=["私有原文件正文"], tail=[], total=1))])
        self.assertEqual(self.previews(markup), [out["head"][1]])
        self.assertLess(markup.index('class="es output-preview"'), markup.index('class="body"'))
        self.assertIn('class="tc grp"', markup)
        self.assertNotIn('class="tc grp open"', markup)
        self.assertNotIn('class="t open"', markup)
        self.assertNotIn("私有原文件正文", markup)

    def test_output_preview_raw_escapes_and_bounds_output(self):
        output = "password=secret-value <script>alert(1)</script> " + "长" * 160
        out = dict(head=[output], tail=[], total=1)
        markup = render([tool(str(i), out=out) for i in range(5)])[1]
        previews = self.previews(markup)
        self.assertEqual(len(previews), 2)
        self.assertTrue(all(len(x) <= 120 and x.endswith("…") for x in previews))
        self.assertIn("secret-value", " ".join(previews))  # 本地展示原文
        self.assertIn("password=secret-value", previews[0])
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;script&gt;", markup)

    def test_output_preview_skips_non_bash_empty_and_sensitive_commands(self):
        out = dict(head=[""], tail=["19:23:34", "[exited with code 0]", "有用输出"], total=4)
        tools = [tool("r", "read", out=out), tool("g", "grep", out=out), tool("empty"),
                 dict(tool("secret"), arg="cat /tmp/account.txt", out=dict(head=["unlabelled-password"], tail=[], total=1)),
                 tool("bash", out=out)]
        self.assertEqual(self.previews(render(tools)[1]), ["有用输出"])

    def test_output_preview_hides_truncated_command_with_private_suffix(self):
        command = "echo " + "a" * 210 + "; cat /tmp/account.txt"
        rows = [dict(type="assistant", message=dict(content=[dict(type="tool_use", id="long", name="Bash", input=dict(command=command))])),
                dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="long", content="unlabelled-password")]))]
        group = sess._parse([json.dumps(row) for row in rows])[0]
        self.assertEqual(len(group[1][0]["arg"]), 200)
        self.assertNotIn("account.txt", group[1][0]["arg"])
        markup = th.item(group)[1]
        self.assertEqual(self.previews(markup), [])
        self.assertIn("unlabelled-password", markup)  # 原明细保留在折叠体中

    def test_complete_output_note_only_when_public_full_view_exists(self):
        out = dict(head=["a", "b", "c", "d", "e"], tail=[], total=5)
        for name, full, expected in (("Bash", False, False), ("UnknownTool", True, False), ("Bash", True, True)):
            with self.subTest(name=name, full=full):
                t = dict(tool(out=out), name=name)
                markup = th.tool(t, full=full)
                self.assertEqual("可查看完整输出" in markup, expected)
                self.assertEqual('data-content-output="1"' in markup, expected)

    def test_failed_read_shows_public_error_without_file_body(self):
        error = "File does not exist: /missing.txt"
        rows = [dict(type="assistant", message=dict(content=[dict(type="tool_use", id="r1", name="Read", input=dict(file_path="/missing.txt"))])),
                dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="r1", is_error=True, content=error)]))]
        group = sess._parse([json.dumps(row) for row in rows])[0]
        markup = th.item(group, full=True)[1]
        self.assertIn(error, markup)
        self.assertNotIn('data-content-input="1"', markup)
        self.assertNotIn('data-content-output="1"', markup)

    def test_single_and_pair_have_one_collapsed_summary(self):
        for n in (1, 2):
            with self.subTest(n=n):
                _, h = render([tool(str(i), desc="列目录") for i in range(n)], last=True)
                self.assertIn('class="tc grp"', h)
                self.assertEqual(h.count('class="tsum"'), 1)
                self.assertIn(f"跑了 {n} 条命令", summary(h))
                self.assertNotIn("执行了", h)
                self.assertNotIn('class="tc grp open"', h)

    def test_counts_follow_verbs_in_first_seen_order(self):
        ts = [tool(str(i)) for i in range(3)] + [tool("w", "write"), tool("w2", "write")]
        self.assertEqual(summary(render(ts)[1]), "跑了 3 条命令 · 改了 a.py")

    def test_single_object_is_escaped_and_uses_description_or_basename(self):
        for t, expected in ((tool(desc="检查 <目录> & 文件"), "跑了 1 条命令 检查 <目录> & 文件"),
                            (tool(kind="read"), "读了 1 个文件 a.py")):
            with self.subTest(kind=t["kind"]):
                h = render([t])[1]
                self.assertEqual(summary(h), expected)
                self.assertNotIn("<目录>", h)

    def test_error_red_wait_open_even_for_single_tool(self):
        for n in (1, 3):
            with self.subTest(n=n):
                err = render([tool(str(i), status="err") for i in range(n)])[1]
                self.assertIn('class="tc grp err"', err)
                waiting = render([tool(str(i), status="run") for i in range(n)], wait=True)[1]
                self.assertIn('class="tc grp open"', waiting)
                self.assertIn("待确认", summary(waiting))
                self.assertNotIn("进行中", summary(waiting))

    def test_running_group_collapses_and_marks_summary(self):
        h = render([tool(status="run"), tool("b")], last=True)[1]
        self.assertIn('class="tc grp"', h)
        self.assertEqual(summary(h), "跑了 2 条命令进行中")

    def test_edit_diff_shows_outside_collapsed_body_like_terminal(self):
        """改文件的小 diff 默认露在摘要下面（终端里 Update(文件) + 改动行），其余命令仍收在折叠体里。"""
        d = dict(file="a.py", add=2, **{"del": 1}, isNew=False,
                 hunks=[dict(os=3, ns=3, lines=[["-", "x"], ["+", "y"], ["+", "z"]])])
        h = render([tool(kind="edit", diff=d), tool("b")])[1]
        self.assertIn('class="eb"', h)
        self.assertIn("加了 2 行，删了 1 行", h)
        self.assertIn('<div class="md">', h)
        self.assertLess(h.index('class="eb"'), h.index('class="body"'))
        self.assertEqual(h.count('<div class="md">'), 1)  # 折叠体里不再重复一份
        self.assertNotIn('class="tc grp open"', h)

    def test_worktree_enter_exit_shown_outside_collapsed_body(self):
        """进入 / 退出 worktree 像终端一样直接露出：「● 进入 worktree 名」+「⎿ 分支 · 目录」，不收进折叠体。"""
        enter = dict(tool("e", "tree"), name="EnterWorktree", arg="EnterWorktree board-tree",
                     out=dict(head=["Created worktree at “/r/wt/board-tree” on branch “worktree-board-tree”. x"], tail=[], total=1))
        h = render([enter, tool("b")])[1]
        self.assertIn('class="eb"', h)
        self.assertIn("<b>进入</b> worktree board-tree", h)
        self.assertIn("新建分支 worktree-board-tree", h)
        self.assertLess(h.index('class="eb"'), h.index('class="body"'))
        self.assertIn("进入 worktree", summary(h))

    def test_todo_list_shown_inline_last_snapshot_only(self):
        """任务清单像终端那样直接露出 ☒ / ◼ / ☐，一组里只露最后一次（前面的是旧快照）；没有清单的不露。"""
        old = dict(tool("o", "todo"), name="TodoWrite", arg="1 项", todos=[dict(s="pending", c="旧快照项")])
        new = dict(tool("n", "todo"), name="TodoWrite", arg="3 项", todos=[dict(s="completed", c="读代码"), dict(s="in_progress", c="改样式"), dict(s="pending", c="写<测试>")])
        h = render([old, new, tool("b")])[1]
        self.assertIn("<b>更新任务清单</b> 1/3", h)
        for want in ("☒", "◼", "☐", "写&lt;测试&gt;"):
            self.assertIn(want, h)
        self.assertEqual(h.count('class="td '), 3)
        self.assertLess(h.index('class="eb"'), h.index('class="body"'))
        self.assertNotIn("旧快照项", h.split('class="body"')[0])
        self.assertNotIn('class="td ', render([dict(tool("o", "todo"), name="TodoWrite", arg="0 项")])[1])

    def test_new_file_diff_header_says_new(self):
        d = dict(file="a.py", add=1, **{"del": 0}, isNew=True, hunks=[dict(os=0, ns=1, lines=[["+", "hello"]])])
        h = render([tool(kind="write", diff=d)])[1]
        self.assertIn("新建", h)
        self.assertIn("1 行", h)

    def test_group_key_survives_count_and_result_changes(self):
        bid, h = render([tool(status="run")])
        bid2, h2 = render([tool(), tool("b")])
        self.assertEqual(bid, bid2)
        self.assertIn(f'data-k="g:{bid}"', h)
        self.assertIn(f'data-k="g:{bid}"', h2)
        self.assertNotEqual(re.search(r'data-v="(.*?)"', h).group(1),
                            re.search(r'data-v="(.*?)"', h2).group(1))

    def test_summary_reuses_toggle_memory_and_blankfocus_guard(self):
        self.assertIn('"[data-tog],[data-all],.dmore"', ui.TOOLS_JS)
        self.assertIn('tset(p.dataset.k,p.classList.contains("open"))', ui.TOOLS_JS)
        self.assertIn('e.classList.toggle("open",!!v)', ui.TOOLS_JS)
        self.assertNotIn(".tc", BF_JS)  # 工具卡切换完成后也回焦点

    def test_old_todo_widget_is_hidden_at_every_width(self):
        """旧的「任务清单 x/y」挂件停用：不管有没有清单、宽屏窄屏，都不再显示，清单只走对话末尾那张卡。"""
        self.assertNotIn('class="tbar"', ui.TOOLS_JS)  # 不再拼那份挂件
        self.assertNotIn("全部完成", ui.TOOLS_JS)
        self.assertIn('function todo(t){TD=t;var b=$("todo");if(b)b.hidden=true}', ui.TOOLS_JS)
        self.assertIn("TODO_BOX", dir(th))  # DOM 留着（只停用显示）

    def test_session_opens_only_latest_waiting_group(self):
        ms = [("tools", [tool("a", status="run")], "a", "t1", []),
              ("tools", [tool("b", status="run")], "b", "t2", [])]
        pane = dict(id="w1:p1", status=sess.appr.BLOCKED)
        groups = sess._bubbles(ms, pane)
        self.assertIn('class="tc grp"', groups[0][1])
        self.assertIn('class="tc grp open"', groups[1][1])
        self.assertIn("待确认", summary(groups[1][1]))
        for _, h in sess._bubbles(ms, pane, lastg=False):
            self.assertIn('class="tc grp"', h)
            self.assertNotIn("待确认", h)


if __name__ == "__main__":
    unittest.main()
