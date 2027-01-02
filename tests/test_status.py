"""status.py 的单测: 用假会话数据跑 classify/format,不碰真实 tower_app.sessions.sessions()。"""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from tower_app import status


def _row(name, kind="interactive", state="idle", at=0, activity="", pane=""):
    return {"sessionId": name, "cwd": f"/x/{name}", "name": name, "kind": kind,
            "state": state, "activity": activity, "activityAt": at, "pane": pane}


def visible_lines(text):
    """模拟 Telegram 展开前的可见行数: expandable quote 折叠段只算 1 行。"""
    n, folded = 0, False
    for line in text.split("\n"):
        if folded:
            if line.endswith("||"):
                folded = False
            continue
        n += 1
        if line.startswith("**>"):
            folded = True
    return n


class TestClassifyAndSort(unittest.TestCase):
    def test_order_waiting_busy_idle(self):
        rows = [_row("闲a", state="idle", at="2026-01-01T00:00:00Z"),
                _row("忙a", state="working", at="2026-01-02T00:00:00Z"),
                _row("等a", state="waiting", at="2026-01-03T00:00:00Z")]
        waiting, busy, idle = status.classify(rows)
        self.assertEqual([it["name"] for it in waiting], ["等a"])
        self.assertEqual([it["name"] for it in busy], ["忙a"])
        self.assertEqual([it["name"] for it in idle], ["闲a"])

    def test_recency_within_group(self):
        rows = [_row("旧", state="busy", at="2026-01-01T00:00:00Z"),
                _row("新", state="busy", at="2026-01-05T00:00:00Z")]
        _, busy, _ = status.classify(rows)
        self.assertEqual([it["name"] for it in busy], ["新", "旧"])


class TestExclusion(unittest.TestCase):
    def test_central_console_and_background_excluded_by_default(self):
        rows = [_row("中央调度台", state="working"),
                _row("中央调度", state="working"),      # hub 改过名,前缀匹配都得排掉
                _row("总管", state="working"),          # 2026-09-25 改名总管,新旧都认
                _row("后台任务", kind="background", state="working"),
                _row("正常会话", state="busy")]
        waiting, busy, idle = status.classify(rows)
        names = [it["name"] for it in busy]
        self.assertEqual(names, ["正常会话"])

    def test_all_flag_includes_background(self):
        rows = [_row("后台任务", kind="background", state="working")]
        _, busy, _ = status.classify(rows, include_bg=True)
        self.assertEqual([it["name"] for it in busy], ["后台任务"])


class TestCountLine(unittest.TestCase):
    def test_zero_buckets_are_omitted(self):
        it = [{"name": "x", "activity": "", "at": ""}]
        self.assertEqual(status.count_line([], it, []), "🟢 在跑 1")
        self.assertEqual(status.count_line(it, [], []), "🟡 要你管 1")
        self.assertEqual(status.count_line(it, it, []), "🟡 要你管 1 · 🟢 在跑 1")

    def test_all_idle_says_so(self):
        idle = [{"name": f"i{i}", "activity": "", "at": ""} for i in range(4)]
        self.assertEqual(status.count_line([], [], idle), "⚪ 全部空闲 4 个")


class TestFullLayout(unittest.TestCase):
    """新排版三要素: 粗体计数首行 + 空行 + 末段 👉 落点。"""

    def _full(self, rows):
        return status.format_full(*status.classify(rows))

    def test_headline_bold_blank_line_and_tail(self):
        text = self._full([_row("等a", state="waiting"), _row("闲a")])
        lines = text.split("\n")
        self.assertTrue(lines[0].startswith("*") and lines[0].endswith("*"))
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[-2], "")
        self.assertTrue(lines[-1].startswith("👉 "))

    def test_tail_points_at_waiting_sessions(self):
        self.assertIn("先回上面", self._full([_row("等a", state="waiting")]))
        self.assertIn("不用你管", self._full([_row("忙a", state="busy")]))

    def test_names_go_in_code_not_escaped_as_text(self):
        text = self._full([_row("tower-frontend", state="busy")])
        self.assertIn("`tower-frontend`", text)
        self.assertNotIn(r"tower\-frontend", text)

    def test_visible_lines_le_8_with_many_sessions(self):
        rows = [_row(f"活{i}", state="busy", at=f"2026-01-{i+1:02d}T00:00:00Z")
                for i in range(15)] + [_row(f"闲{i}") for i in range(9)]
        text = self._full(rows)
        self.assertLessEqual(visible_lines(text), 8)
        self.assertIn("其余 21 个（展开）", text)   # 12 个溢出的活跃 + 9 个空闲

    def test_at_most_three_active_lines_visible(self):
        rows = [_row(f"活{i}", state="busy") for i in range(6)]
        body = self._full(rows).split("\n")
        self.assertEqual(sum(1 for ln in body if ln.startswith(("🟡 ", "🟢 "))), 3)


class TestBrief(unittest.TestCase):
    def test_brief_is_two_lines_with_code_names(self):
        text = status.format_brief(*status.classify(
            [_row("等a", state="waiting"), _row("忙a", state="busy"), _row("闲a")]))
        self.assertEqual(len(text.split("\n")), 2)
        self.assertIn("🟡 `等a`", text)
        self.assertIn("🟢 `忙a`", text)


class TestTaskTag(unittest.TestCase):
    """行前 #id：按 pane/session 匹配 .local/tasks.json，匹配不到就不带号。"""

    def setUp(self):
        self._old_env = os.environ.get("TOWER_TASKS_FILE")

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("TOWER_TASKS_FILE", None)
        else:
            os.environ["TOWER_TASKS_FILE"] = self._old_env

    def test_matched_pane_gets_escaped_id_tag(self):
        rows = [_row("忙a", state="busy", pane="w2M:p23")]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tasks.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"next_id": 4, "tasks": [
                    {"id": 3, "pane": "w2M:p23", "session": "", "state": "running"}]}, f)
            os.environ["TOWER_TASKS_FILE"] = path
            text = status.format_full(*status.classify(rows))
        self.assertIn(status.md2("#3"), text)

    def test_no_match_leaves_line_untagged(self):
        rows = [_row("忙a", state="busy", pane="w2M:p99")]
        os.environ["TOWER_TASKS_FILE"] = "/nonexistent/tasks.json"
        text = status.format_full(*status.classify(rows))
        self.assertNotIn("#", text)
        self.assertIn("忙a", text)


class TestEscaping(unittest.TestCase):
    def test_md2_escapes_every_reserved_char(self):
        self.assertEqual(status.md2("a.b-c_d*e(f)"), r"a\.b\-c\_d\*e\(f\)")

    def test_code_escapes_only_backtick_and_backslash(self):
        self.assertEqual(status.code("a-b.c"), "`a-b.c`")
        self.assertEqual(status.code("a`b\\c"), "`a\\`b\\\\c`")


class TestMainSyncsFirst(unittest.TestCase):
    def test_main_calls_sync_before_reading_sessions(self):
        with patch("tower_app.status.sync") as mock_sync, \
             patch("tower_app.status.sessions", return_value=[]):
            status.main()
        mock_sync.assert_called_once()


if __name__ == "__main__":
    unittest.main()
