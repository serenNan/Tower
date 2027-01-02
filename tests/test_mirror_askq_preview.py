"""预览选择题回归：herdr 和按键均 mock，transcript 使用临时文件。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_mirror_sessions import ms, SPACES
from tests.test_mirror_approve import CLAUDE
import tower_app.features.web.home.mirror_priority as priority

ap = ms.appr
SCREEN = (Path(__file__).parent / "fixtures" / "claude_askq_preview_real.txt").read_text(encoding="utf-8")
QUESTION = "操作员原话只要求提示。新加那句留哪个版本？"
QUESTIONS = [{"question": QUESTION, "header": "改法", "options": [{"label": "只留提示"}, {"label": "提示 + 传真留栏"}]}]


class TestRealPreview(unittest.TestCase):
    def test_parse_real_screen(self):
        card = ap.parse_prompt(SCREEN)
        self.assertIsNotNone(card)
        self.assertEqual(card["q"].splitlines()[-1], QUESTION)
        self.assertEqual([(o["n"], o["t"]) for o in card["opts"]], [(1, "只留提示"), (2, "提示 + 传真留栏")])
        self.assertTrue(card["preview"])
        self.assertTrue(all("d" not in o for o in card["opts"]))

    def test_preview_can_touch_labels_and_notes(self):
        import re
        # 变体只用于边界测试，原始 fixture 保持逐字节不变。
        screen = re.sub(r"(?<=提示) +(?=┌)|(?<=留栏) +(?=│)", "", SCREEN)
        screen = screen.replace("┘\n\n", "┘\n")
        card = ap.parse_prompt(screen)
        self.assertEqual([o["t"] for o in card["opts"]], ["只留提示", "提示 + 传真留栏"])
        self.assertTrue(all("d" not in o for o in card["opts"]))

    def test_choose_sends_digit_then_enter(self):
        for pending in (None, ("ask-preview", QUESTIONS)):
            for n in (1, 2):
                with self.subTest(pending=pending, n=n), mock.patch.object(ap, "read_screen", return_value=SCREEN), \
                        mock.patch.object(ap.askq, "pending", return_value=pending), mock.patch.object(ap.subprocess, "run") as run:
                    run.return_value.returncode = 0
                    self.assertEqual(ap.choose({"id": "w1:p1", "agent": "claude", "status": ap.BLOCKED}, n), (202, "已选择"))
                    self.assertEqual(run.call_args.args[0], ["herdr", "pane", "send-keys", "w1:p1", str(n), "Enter"])


class TestIdleAskPreview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "project" / "preview.jsonl"
        self.path.parent.mkdir()
        self.use = {"type": "tool_use", "id": "ask-preview", "name": "AskUserQuestion", "input": {"questions": QUESTIONS}}
        self.write(self.use)
        self.raw = {"pane_id": "w1:p1", "workspace_id": "w1", "label": "预览", "agent_status": "idle",
                    "agent_session": {"value": "preview"}, "agent": "claude"}
        patches = [mock.patch.dict(os.environ, {"TOWER_CLAUDE_PROJECTS": tmp.name}),
                   mock.patch.object(ms.pb, "_herdr", side_effect=lambda *a: json.dumps(
                       {"result": {"panes": [self.raw]}} if a[0] == "pane" else SPACES)),
                   mock.patch.object(ap, "read_screen", return_value=SCREEN)]
        for patch in patches:
            value = patch.start()
            self.addCleanup(patch.stop)
        self.read = value

    def write(self, *blocks):
        self.path.write_text("\n".join(json.dumps({"message": {"content": [b]}}) for b in blocks), encoding="utf-8")

    def pane(self):
        with mock.patch.object(ms, "_SESSION_CACHE", None):  # Each fixture mutation represents a new discovery.
            return ms.sessions()[0][1][0]

    def test_idle_pending_preview_is_blocked_across_mirror(self):
        pane = self.pane()
        self.assertEqual((pane["status"], pane["color"]), (ap.BLOCKED, "var(--old)"))
        self.assertEqual(ms.mirror_list.indicator(pane), ("var(--old)", "等你点选"))
        self.assertEqual(ap.card(pane)["q"], QUESTION)
        self.assertEqual(priority._item(pane, {}, {}, 0)["state"], "blocked")

    def test_no_pending_does_not_read_screen(self):
        self.write()
        self.assertEqual(self.pane()["status"], "空闲")
        self.read.assert_not_called()

    def test_answered_does_not_read_screen(self):
        self.write(self.use, {"type": "tool_result", "tool_use_id": "ask-preview", "content": "甲方案"})
        self.assertEqual(self.pane()["status"], "空闲")
        self.read.assert_not_called()

    def test_pending_without_current_question_stays_idle(self):
        for screen in (None, "普通输出\n1. 甲方案\n2. 乙方案\n❯ ", CLAUDE,
                       SCREEN + "\n已继续执行\n❯ ",
                       SCREEN.replace(QUESTION, "另一题？").replace("☐ 改法", "☐ 其他")):
            with self.subTest(screen=screen):
                self.read.return_value = screen
                self.assertEqual(self.pane()["status"], "空闲")

    def test_running_or_already_blocked_claude_is_not_checked(self):
        for state, expected in (("working", "在跑"), ("blocked", ap.BLOCKED), ("unknown", "空闲")):
            with self.subTest(state=state):
                self.raw["agent_status"] = state
                self.assertEqual(self.pane()["status"], expected)
        self.read.assert_not_called()

    def test_done_claude_is_checked_too(self):
        self.raw["agent_status"] = "done"
        self.assertEqual(self.pane()["status"], ap.BLOCKED)


if __name__ == "__main__":
    unittest.main()
