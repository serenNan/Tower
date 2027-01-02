"""OpenCode 的确认卡与点选：卡片和 Claude 同形并遮码；点选发数字键；打字选项不发键；
发送后以 SQLite 状态确认，确认不到不报成功。herdr 全部 mock，不碰真实会话。"""
import unittest
from unittest import mock

from tower_plugins.ai_opencode import question as questions
from tests.test_mirror_askq_multi import ap
from tests.test_mirror_opencode_waiting import PANE, QUESTION, SCREEN


class CardTest(unittest.TestCase):
    def card(self, q=QUESTION, status=ap.BLOCKED, pane=PANE):
        with mock.patch.object(questions, "pending", return_value=q), \
                mock.patch.object(ap, "read_screen", return_value=SCREEN):
            return ap.card({**pane, "status": status})

    def test_card_has_question_and_options(self):
        c = self.card()
        self.assertEqual(c["q"], QUESTION["q"])
        self.assertEqual([(o["n"], o["t"]) for o in c["opts"]], [(1, "现在提交"), (2, "先不提交")])
        self.assertNotIn("multi", c)

    def test_card_is_raw(self):
        secret = {**QUESTION, "q": "要不要用 sk-abcdef1234567890 这个 key",
                  "opts": [{"n": 1, "t": "用 sk-abcdef1234567890"}]}
        with mock.patch.object(questions, "pending", return_value=secret), \
                mock.patch.object(ap, "read_screen", return_value=SCREEN):
            c = ap.card(PANE)
        self.assertIn("sk-abcdef1234567890", str(c))  # 本机审批卡原文

    def test_multi_select_card_marks_multi(self):
        multi = {**QUESTION, "multi": True}
        self.assertTrue(self.card(q=multi).get("multi"))

    def test_no_options_gives_empty_card_not_fake(self):
        self.assertEqual(self.card(q=None)["opts"], [])

    def test_not_waiting_gives_none(self):
        self.assertIsNone(self.card(status="在跑"))

    def test_claude_still_uses_transcript(self):
        claude = {**PANE, "agent": "claude"}
        with mock.patch.object(questions, "pending", side_effect=AssertionError("不该读 OpenCode")), \
                mock.patch.object(ap.askq, "pending", return_value=None), \
                mock.patch.object(ap, "read_screen", return_value=SCREEN):
            ap.card({**claude, "status": ap.BLOCKED})


class ChooseTest(unittest.TestCase):
    def choose(self, n, q=QUESTION, screen=SCREEN, answered=True, send_rc=0):
        sent = mock.Mock(returncode=send_rc)
        with mock.patch.object(questions, "pending", return_value=q), \
                mock.patch.object(questions, "answered", return_value=answered) as ans, \
                mock.patch.object(ap, "read_screen", return_value=screen), \
                mock.patch.object(ap.subprocess, "run", return_value=sent) as run, \
                mock.patch.object(ap.time, "sleep"):
            code, msg = ap.choose(PANE, n)
        return code, msg, run, ans

    def test_pick_sends_digit_and_confirms(self):
        code, msg, run, ans = self.choose(2)
        self.assertEqual(code, 202)
        self.assertEqual(run.call_args.args[0][-1], "2")
        self.assertEqual(ans.call_args.args[0], "prt_1")

    def test_bad_option_number_rejected(self):
        for n in (0, 10, "1", None, True, 1.0):
            code, _, run, _ = self.choose(n)
            self.assertEqual(code, 400, n)
            run.assert_not_called()

    def test_changed_screen_does_not_send(self):
        code, _, run, _ = self.choose(1, screen="\n".join(["别的问题", "  ↑↓ select  enter submit  esc dismiss"]))
        self.assertEqual(code, 409)
        run.assert_not_called()

    def test_typed_option_does_not_send(self):
        typed = {**QUESTION, "opts": [{"n": 1, "t": "Type your own answer", "type": "text"}]}
        code, msg, run, _ = self.choose(1, q=typed, screen="\n".join(["要现在提交吗？", "  1. Type your own answer",
                                                                  "  ↑↓ select  enter submit  esc dismiss"]))
        self.assertEqual(code, 409)
        self.assertIn("打字", msg)
        run.assert_not_called()

    def test_unconfirmed_after_send_reports_not_success(self):
        code, msg, run, _ = self.choose(1, answered=False)
        self.assertNotEqual(code, 202)
        self.assertEqual(run.call_count, 1)  # 不重复发

    def test_confirms_after_writes_land(self):
        # 实测落库有延迟：前两次读还是 False，第三次才 True —— 不能提前报失败
        sent = mock.Mock(returncode=0)
        with mock.patch.object(questions, "pending", return_value=QUESTION), \
                mock.patch.object(questions, "answered", side_effect=[False, False, True, True, True]), \
                mock.patch.object(ap, "read_screen", return_value=SCREEN), \
                mock.patch.object(ap.subprocess, "run", return_value=sent) as run, \
                mock.patch.object(ap.time, "sleep"):
            code, msg = ap.choose(PANE, 1)
        self.assertEqual(code, 202)
        self.assertEqual(run.call_count, 1)

    def test_answered_unknown_is_not_success(self):
        code, _, _, _ = self.choose(1, answered=None)
        self.assertNotEqual(code, 202)

    def test_wrong_question_on_screen_does_not_send(self):
        # 连着问两道题时，屏上残留的是上一道：不发键，免得点错位置
        code, msg, run, _ = self.choose(1, screen="\n".join(["上一个问题？", "  1. 甲", "  2. 乙",
                                                            "  ↑↓ select  enter submit  esc dismiss"]))
        self.assertEqual(code, 409)
        run.assert_not_called()

    def test_multi_select_requires_submit(self):
        code, msg, run, _ = self.choose(1, q={**QUESTION, "multi": True})
        self.assertEqual(code, 409)
        run.assert_not_called()

    def test_multiple_questions_require_full_submit(self):
        # 一次问多道：点单题只发一个键会让界面停在下一题、永远等不到结束，必须整卷提交
        two = {"id": "prt_two", "q": "第一步做什么？", "cur": 0,
               "opts": [{"n": 1, "t": "写代码"}, {"n": 2, "t": "先调研"}],
               "qs": [{"q": "第一步做什么？", "opts": [{"n": 1, "t": "写代码"}, {"n": 2, "t": "先调研"}]},
                      {"q": "第二步做什么？", "opts": [{"n": 1, "t": "跑测试"}, {"n": 2, "t": "直接发布"}]}]}
        code, msg, run, _ = self.choose(2, q=two)
        self.assertEqual(code, 409)
        self.assertIn("多", msg)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class MultiSubmitTest(unittest.TestCase):
    """多选/多题提交：同样发数字键，但取题目要来自 OpenCode 数据源，确认也看 SQLite。"""

    MULTI = {"id": "prt_m", "q": "要改哪些？", "multi": True,
             "opts": [{"n": 1, "t": "前端"}, {"n": 2, "t": "后端"}]}

    def submit(self, body, multi=MULTI, answered=True):
        import tower_app.features.web.chat.mirror_askq_send as send
        sent = mock.Mock(returncode=0)
        screen = "\n".join(["要改哪些？", "  1. 前端", "  2. 后端", "  ↑↓ select  enter submit  esc dismiss"])
        with mock.patch.object(questions, "pending", return_value=multi), \
                mock.patch.object(questions, "answered", return_value=answered), \
                mock.patch.object(ap, "read_screen", return_value=screen), \
                mock.patch.object(send.subprocess, "run", return_value=sent) as run, \
                mock.patch.object(send.time, "sleep"):
            code, msg = send.submit(PANE, body)
        return code, msg, run, send

    def test_multi_submit_sends_digits_then_enter(self):
        # 实测：数字键勾选（不动光标）-> 确认页 -> Enter 提交。Claude 是确认页按 1，OpenCode 是 Enter。
        code, _, run, _ = self.submit({"multi": [1, 2]})
        self.assertEqual(code, 202)
        keys = [c.args[0][-1] for c in run.call_args_list]
        self.assertEqual(keys, ["1", "2", "Right", "Enter"])

    def test_multi_submit_unconfirmed_not_success(self):
        code, _, _, _ = self.submit({"multi": [1]}, answered=False)
        self.assertNotEqual(code, 202)

    def test_multi_submit_does_not_read_claude_transcript(self):
        _, _, _, send = self.submit({"multi": [1]})
        with mock.patch.object(send.appr, "_build", side_effect=AssertionError("不该走 Claude 路径")):
            code, _, _, _ = self.submit({"multi": [1]})
        self.assertEqual(code, 202)


class TwoQuestionSubmitTest(unittest.TestCase):
    """一次问两道单选：数字键逐题作答（单选自动跳下一题），最后确认页 Enter 提交。
    实测 OpenCode：q1 按 2 → 自动到 q2；q2 按 1 → 进 Review；Review 按 Enter → 落库两题都答。"""

    TWO = {"id": "prt_two", "q": "第一步做什么？", "header": "第一步",
           "opts": [{"n": 1, "t": "写代码"}, {"n": 2, "t": "先调研"}], "cur": 0,
           "qs": [{"q": "第一步做什么？", "header": "第一步", "multi": False,
                   "opts": [{"n": 1, "t": "写代码"}, {"n": 2, "t": "先调研"}]},
                  {"q": "第二步做什么？", "header": "第二步", "multi": False,
                   "opts": [{"n": 1, "t": "跑测试"}, {"n": 2, "t": "直接发布"}]}]}
    SCREEN = "\n".join(["   第一步   第二步   Confirm", "  第一步做什么？", "  1. 写代码", "  2. 先调研",
                        "  ⇆ tab  ↑↓ select  enter confirm  esc dismiss", "  • OpenCode 1.19.3"])

    def submit(self, body, card=None, answered=True, screen=None):
        import tower_app.features.web.chat.mirror_askq_send as send
        sent = mock.Mock(returncode=0)
        with mock.patch.object(questions, "pending", return_value=card or self.TWO), \
                mock.patch.object(questions, "answered", return_value=answered), \
                mock.patch.object(ap, "read_screen", return_value=screen or self.SCREEN), \
                mock.patch.object(send.subprocess, "run", return_value=sent) as run, \
                mock.patch.object(send.time, "sleep"):
            code, msg = send.submit(PANE, body)
        return code, msg, [c.args[0][-1] for c in run.call_args_list]

    def test_two_single_choice_submits_with_enter(self):
        code, _, keys = self.submit({"answers": [[2], [1]]})
        self.assertEqual(code, 202)
        self.assertEqual(keys, ["2", "1", "Enter"])

    def test_two_questions_unconfirmed_is_not_success(self):
        code, _, _ = self.submit({"answers": [[2], [1]]}, answered=False)
        self.assertNotEqual(code, 202)

    def test_wrong_question_count_rejected(self):
        # 题数对不上 = 确认框已变；既不答也不发键
        code, _, keys = self.submit({"answers": [[2]]})
        self.assertIn(code, (400, 409))
        self.assertEqual(keys, [])
