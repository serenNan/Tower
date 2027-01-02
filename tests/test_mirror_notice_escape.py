"""#I 后台命令通知双重转义：transcript 的 <task-notification><summary> 里命令已是 XML 实体（2&gt;&amp;1），
渲染时再 escape 一次就成了 &amp;gt;。bg 行要先 unescape 一次再转义，其它小字行不变。
走真实链路 line() -> _parse() -> ms._bubble()，helpers 复用 test_mirror_render_a。"""
import sys
import unittest
from pathlib import Path

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402
from tower_app.features.web.chat.mirror_transcript_parse import _parse  # noqa: E402

from tests.test_mirror_render_a import line, parse, user  # noqa: E402


class TestBackgroundNoticeEscape(unittest.TestCase):
    TPL = ('<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>T1</tool-use-id>\n'
           '<status>completed</status>\n<summary>Background command "{cmd}" completed (exit code 0)</summary>\n'
           '</task-notification>')

    def bg_html(self, cmd):
        """走真实链路：transcript 行 -> 解析 -> 气泡渲染。"""
        start = line(type="assistant", timestamp="2026-10-22T06:00:00.000Z",
                     message={"role": "assistant", "content": [{"type": "tool_use", "id": "T1", "name": "Bash", "input": {"command": "x"}}]})
        got = parse(start, user(self.TPL.format(cmd=cmd), ts="2026-10-22T06:02:03.000Z"))
        bg = [m for m in got if m[0] == "bg"]
        self.assertEqual(len(bg), 1)
        return ms._bubble(bg[0][0], bg[0][1], bg[0][2], bg[0][3])[1]

    def test_redirect_not_double_escaped(self):
        """真实样本：2>&1 在 summary 里是 2&gt;&amp;1，页面应显示 2>&1 而不是 2&gt;&amp;1。"""
        h = self.bg_html('sleep 45; do herdr pane read w3J:pQ9 --source visible 2&gt;&amp;1 | grep -q "esc to interrupt" || break; done')
        self.assertIn("2&gt;&amp;1", h)
        self.assertNotIn("&amp;gt;", h)
        self.assertNotIn("&amp;amp;", h)

    def test_and_and_not_double_escaped(self):
        h = self.bg_html("cd ~/Projects/Tower &amp;&amp; pytest -q")
        self.assertIn("&amp;&amp;", h)
        self.assertNotIn("&amp;amp;amp;", h)
        self.assertNotIn("&amp;amp;&amp;amp;", h)

    def test_lt_not_double_escaped(self):
        h = self.bg_html("cat &gt; $S/a &lt; b")
        self.assertIn("&gt;", h)
        self.assertIn("&lt;", h)
        self.assertNotIn("&amp;lt;", h)

    def test_entities_still_escaped_no_xss(self):
        for cmd in ("&lt;script&gt;alert(1)&lt;/script&gt;", "<script>alert(1)</script>", "<img src=x onerror=alert(1)>"):
            h = self.bg_html(cmd)
            self.assertNotIn("<script", h.lower(), cmd)
            self.assertNotIn("<img", h.lower(), cmd)
            self.assertIn("&lt;", h, cmd)

    def test_plain_command_unchanged(self):
        h = self.bg_html("pytest -q")
        self.assertIn("后台命令完成", h)
        self.assertIn("pytest -q · 退出码 0", h)

    def test_done_and_ans_rows_unchanged(self):
        """done/ans 的文本不是 XML 实体来的，保持原样转义一次。"""
        self.assertIn("用时 1 分 14 秒", ms._bubble("done", "", "74", "t")[1])
        self.assertEqual(ms._bubble("ans", "", "a &amp; b", "t")[1].count("&amp;amp;"), 1)
        self.assertIn('class="b ans"', ms._bubble("ans", "", "问 → 答", "t")[1])

    def test_non_background_notification_dropped(self):
        n = '<task-notification><status>completed</status><summary>Agent "x" finished</summary></task-notification>'
        self.assertEqual(parse(user(n)), [])


if __name__ == "__main__":
    unittest.main()
