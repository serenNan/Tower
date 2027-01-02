"""聊天里的后台命令：Codex、Antigravity 与 Claude 同一种小字，输入框下同一行计数。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tests.test_bgtasks import FIXTURES  # noqa: E402
from tower_app.features.sessions.bgtasks import timeline  # noqa: E402
from tower_app.features.web.chat import mirror_background, mirror_notes  # noqa: E402
from tower_app.features.web.chat.mirror_transcript_parse import _parse  # noqa: E402


def rows(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["rows"]


def notes(items):
    return [(m[1], m[2]) for m in _parse([json.dumps(r).encode() for r in items]) if m[0] == "bg"]


def turn(row, kind="task_complete"):
    return {"timestamp": row["timestamp"], "type": "event_msg", "payload": {"type": kind, "turn_id": "t"}}


class TestAgy(unittest.TestCase):
    def test_commands_only_timers_and_subagents_have_their_own_place(self):
        self.assertEqual(notes(rows("agy")), [
            ("completed", "npm test · 用时 1 分 40 秒"), ("stopped", "npm run dev · 用时 10 秒"), ("stopped", "sleep 999 · 用时 10 秒")])

    def test_exit_code_from_the_tool_not_from_output(self):
        launch, *_, end = rows("agy")[:7]
        def said(tail):
            return notes([launch, dict(end, content=end["content"].replace("\nok", "\n" + tail))])
        self.assertEqual(said("Duration: 1m40s\nCommand exited with code 1.\n\nCommand output:\nboom"), [("failed", "npm test · 退出码 1 · 用时 1 分 40 秒")])
        self.assertEqual(said("Command exited with code 0.\n\nCommand output:\nCommand exited with code 9."), [("completed", "npm test · 退出码 0 · 用时 1 分 40 秒")])

    def test_output_cannot_fake_a_failure(self):
        launch, *_, end = rows("agy")[:7]
        plain = dict(end, content=end["content"].replace("\nok", "\nhi\nCommand exited with code 9.\n"))
        self.assertNotEqual(plain["content"], end["content"])
        self.assertEqual(notes([launch, plain]), [("completed", "npm test · 用时 1 分 40 秒")])
        i = end["content"].index("content=") + 8
        quoted = 'Task id "x" finished with result:\nCommand exited with code 1.\n\nCommand output:\n'
        still = dict(end, content=end["content"][:i] + "Background command is still running\n" + quoted)
        self.assertEqual(notes([launch, still]), [])

    def test_leading_cd_is_dropped(self):
        launch, end = rows("agy")[0], rows("agy")[6]
        launch = dict(launch, content=launch["content"].replace("npm test", "cd /tmp/demo && npm test"))
        self.assertEqual(notes([launch, end]), [("completed", "npm test · 用时 1 分 40 秒")])

    def test_command_sent_to_background_is_not_a_failure(self):
        launch = rows("agy")[0]
        call = {"step_index": 0, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": launch["created_at"],
                "tool_calls": [{"name": "run_command", "args": {"CommandLine": "npm test"}}]}
        tools = [t for m in _parse([json.dumps(r).encode() for r in (call, launch)]) if m[0] == "tools" for t in m[1]]
        self.assertEqual([t["status"] for t in tools], ["ok"])


class TestCodex(unittest.TestCase):
    def test_only_commands_that_outlive_the_turn(self):
        got = rows("codex")
        self.assertEqual(notes(got), [])  # 回合里等到的不说
        self.assertEqual(notes([*got[:2], turn(got[1]), *got[2:]]), [("completed", "npm test · 退出码 0 · 用时 31 秒")])

    def test_failed_exit(self):
        got = rows("codex")
        bad = json.loads(json.dumps(got[6]).replace("exited with code 0", "exited with code 2"))
        self.assertEqual(notes([*got[:2], turn(got[1]), got[5], bad]), [("failed", "npm test · 退出码 2 · 用时 31 秒")])


    def test_snapshot_waits_for_the_exit_code(self):
        got = rows("codex")

        def text(row, old, new):
            out = json.dumps(row).replace(old, new)
            self.assertNotEqual(out, json.dumps(row))
            return json.loads(out)
        head = [*got[:2], turn(got[1])]
        gone = text(got[4], "42: running", "42: exited; poll to collect")
        self.assertEqual(notes([*head, gone, got[5], text(got[6], "code 0", "code 2")]), [("failed", "npm test · 退出码 2 · 用时 31 秒")])
        self.assertEqual(notes([*head, got[5], text(got[6], "code 0", "signal 9")]), [("failed", "npm test · 用时 31 秒")])
        self.assertEqual(notes([*head, gone]), [])  # 还可能去取结果，先不说
        self.assertEqual([n[0] for n in notes([*head, gone, turn(got[6])])], ["ended"])
        self.assertIn("后台命令已结束", mirror_notes.render("bg", "ended", "npm test", "", "x"))

    def test_failed_without_exit_code_is_not_given_one(self):
        got = rows("codex")
        item = turn(got[6], "item_completed")
        item["payload"]["item"] = {"type": "CommandExecution", "process_id": "42", "status": "failed"}
        self.assertEqual(notes([*got[:2], turn(got[1]), item]), [("failed", "npm test · 用时 31 秒")])


class TestSharedLook(unittest.TestCase):
    def test_claude_rows_are_left_alone(self):
        got = rows("claude")
        self.assertIs(timeline.insert(got), got)

    def test_command_text_is_shown_literally(self):
        first = rows("agy")[0]
        odd = dict(first, content=first["content"].replace("npm test", "echo '<b>&amp;</b>' 2>&1"))
        (state, text), *_ = notes([odd, rows("agy")[6]])
        out = mirror_notes.render("bg", state, text, "", "x")
        self.assertIn("后台命令完成", out)
        self.assertIn("&lt;b&gt;&amp;amp;&lt;/b&gt;&#x27; 2&gt;&amp;1", out)

    def test_guest_page_without_tools_hides_the_command(self):
        from tower_plugins.share import masking
        msg = [{"id": "x", "v": 1, "html": mirror_notes.render("bg", "completed", "npm test", "", "x")}]
        for clean in (masking.sanitize, masking.sanitize_native):
            self.assertEqual(clean(msg, show_tools=False), [])
            self.assertIn("npm test", clean(msg, show_tools=True)[0]["html"])

    def test_guest_page_without_tools_hides_the_thinking(self):
        from tower_plugins.share import masking
        one = mirror_notes.render("think", "", "先看示例合计", "", "x")
        many = mirror_notes.render("think", [("第一段示例", ""), ("第二段示例", "")], "第一段示例\n\n第二段示例", "", "y")
        for raw, word in ((one, "先看示例合计"), (many, "第二段示例")):
            msg = [{"id": "x", "v": 1, "html": raw}]
            for clean in (masking.sanitize, masking.sanitize_native):
                self.assertEqual(clean(msg, show_tools=False), [])
                self.assertIn(word, clean(msg, show_tools=True)[0]["html"])

    def test_count_under_the_input(self):
        n = {"shells": 3, "monitors": 1, "agents": 0}
        with mock.patch.object(mirror_background.line_bg, "pending", return_value=n):
            self.assertEqual(mirror_background.footer({"id": "w1:p1", "agent": "agy", "status": "在跑"}), {"shells": 2, "agents": 0})
            self.assertEqual(mirror_background.footer({"id": "w1:p1", "agent": "codex", "status": "空闲"}), {"shells": 2, "agents": 0})
            self.assertIsNone(mirror_background.footer({"id": "w1:p1", "agent": "codex", "status": "在跑"}))
        with mock.patch.object(mirror_background.line_bg, "pending", return_value={}):
            self.assertIsNone(mirror_background.footer({"id": "w1:p1", "agent": "pi"}))
            self.assertIsNone(mirror_background.footer(None))


if __name__ == "__main__":
    unittest.main()
