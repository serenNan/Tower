"""选择题卡在「Submit answers」确认页：herdr 报 idle 时仍要判成在等你；卡片明确写待提交。屏幕为推断样本，herdr 全 mock。"""
import json
import unittest
from pathlib import Path
from unittest import mock

from tests.test_mirror_askq_multi import Q_TOP, PANE, ap
from tests.test_mirror_askq_review import REVIEW
from tower_app.features.web.chat.mirror_ui_appr import APPR_JS

CLAUDE_PANE = {**PANE, "agent": "claude"}
FOOTER = "Enter to select · Tab/Arrow keys to navigate · Esc to cancel\n"


class TestStuckReview(unittest.TestCase):
    def wait(self, screen, pending=("t1", [Q_TOP])):
        with mock.patch.object(ap.askq, "pending", return_value=pending[1] if pending else None), \
                mock.patch.object(ap, "read_screen", return_value=screen):
            return ap.waiting_ask(CLAUDE_PANE)

    def test_review_page_counts_as_waiting_with_or_without_footer(self):
        self.assertTrue(self.wait(REVIEW))
        self.assertTrue(self.wait(REVIEW + FOOTER))

    def test_new_footer_wording_still_counts_as_waiting(self):
        """2.1.357 实拍：页脚改小写、顺序也换了；单选、多选、两题、确认页都要认。"""
        def ask(q, head, *opts):
            return {"question": q, "header": head, "multiSelect": head == "配料", "options": [{"label": o, "description": ""} for o in opts]}
        two = [ask("配料？（可多选）", "配料", "芝士", "火腿", "橄榄"), ask("大小？", "大小", "大", "小")]
        for name, asks in (("ask", [ask("你喜欢红色还是蓝色？", "红还是蓝", "红色", "蓝色")]), ("ask_multi", two), ("ask_two", two), ("ask_review", two)):
            with self.subTest(name):
                screen = (Path(__file__).parent / f"fixtures/claude_{name}_v357.txt").read_text(encoding="utf-8")
                self.assertTrue(self.wait(screen, ("t1", asks)))
                self.assertFalse(self.wait(screen + "\n❯ 后来又输入的字\n", ("t1", asks)))  # 页脚不在最底下：是旧输出

    def test_session_name_line_under_the_form(self):
        """2.1.358 实拍：提问框最底下多一条带会话名的横线；窄窗口里题目还会折行、每行前画竖线。"""
        def ask(q, head, *opts):
            return {"question": q, "header": head, "multiSelect": head == "范围", "options": [{"label": o, "description": ""} for o in opts]}
        one = [ask("同意我现在只读看这次的结果吗？", "看结果", "同意（建议）", "不同意")]
        two = [ask("这次要一起处理哪几家公司的单子，可以多选，没选的先放着不动？", "范围", "丑方", "戊方", "乙方"), ask("什么时候开始？", "时间", "现在", "晚上")]
        for name, asks, opts in (("ask", one, 3), ("ask_multi", two, 3), ("ask_narrow", two, 3), ("ask_review", two, 2)):
            with self.subTest(name):
                screen = (Path(__file__).parent / f"fixtures/claude_{name}_v358.txt").read_text(encoding="utf-8")
                self.assertTrue(self.wait(screen, ("t1", asks)))
                self.assertFalse(self.wait(screen + "\n❯ 后来又输入的字\n", ("t1", asks)))
                with mock.patch.object(ap.askq, "pending", side_effect=lambda p, with_id=False: ("t1", asks) if with_id else asks):
                    self.assertEqual(len(ap._build(CLAUDE_PANE, screen)["opts"]), opts)

    def test_older_text_quoting_another_question_does_not_mislead(self):
        """上面的旧输出原样引用了第 1 题，终端其实停在第 2 题：卡片要认第 2 题，否则代答会按错位置。"""
        asks = [{"question": "这次一起处理哪几家？", "header": "范围", "multiSelect": True, "options": [{"label": "丑方"}, {"label": "戊方"}]},
                {"question": "什么时候开始？", "header": "时间", "options": [{"label": "现在"}, {"label": "晚上"}]}]
        screen = ("⏺ 我会先问：这次一起处理哪几家？\n" + "─" * 60 + "\n  Ask  范围   时间   Submit\n\n  什么时候开始？\n  ❯ 1. 现在\n    2. 晚上\n"
                  "    3. Type something else\n\n  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel\n" + "─" * 40 + " 会话名 ─\n")
        with mock.patch.object(ap.askq, "pending", side_effect=lambda p, with_id=False: ("t1", asks) if with_id else asks):
            self.assertEqual(ap._build(CLAUDE_PANE, screen)["cur"], 1)

    def test_new_review_page_is_labelled_and_drops_the_tab_line(self):
        asks = [{"question": "什么时候开始？", "header": "时间", "options": [{"label": "现在", "description": ""}]}]
        for v in ("357", "358"):
            screen = (Path(__file__).parent / f"fixtures/claude_ask_review_v{v}.txt").read_text(encoding="utf-8")
            with mock.patch.object(ap.askq, "pending", side_effect=lambda p, with_id=False: ("t1", asks) if with_id else asks):
                card = ap._build(CLAUDE_PANE, screen)
            self.assertTrue(card["review"])
            self.assertEqual(card["id"], "t1")
            self.assertNotIn("Submit", card["q"])
            self.assertEqual([o["t"] for o in card["opts"]], ["Submit answers", "Cancel"])

    def test_review_page_without_pending_question_is_not_waiting(self):
        self.assertFalse(self.wait(REVIEW, pending=None))

    def test_incomplete_review_is_not_waiting(self):
        self.assertFalse(self.wait(REVIEW.replace("Ready to submit your answers?\n", "")))

    def test_card_header_says_pending_submit(self):
        self.assertIn("选择题待提交", APPR_JS)
        self.assertIn("a.review", APPR_JS)

class TestSessionRowStatus(unittest.TestCase):
    """左栏、会话页、手机提醒都看这里给的状态：终端在等回答就必须是「等确认」。"""
    def row(self, status, waiting):
        import tower_app.features.web.home.mirror_docs_index as mirror_docs_index
        import tower_plugins.quota.mirror_session_usage as usage
        import tower_plugins.quota.mirror_line_cost_ui as cost
        import tower_app.features.web.home.mirror_session_discovery as disc
        from tower_app.features.web.home import line_status
        api = mock.MagicMock()
        api.DOT, api.IDLE, api.appr.BLOCKED = {"blocked": ("红", "等确认"), "done": ("蓝", "做完"), "working": ("绿", "在跑")}, ("灰", "空闲"), "等确认"
        api.appr.waiting_ask.return_value = waiting
        pane = {"pane_id": "w1:p1", "workspace_id": "w1", "agent": "claude", "agent_status": status, "agent_session": {"value": "sid-1"}}
        api.pb._herdr.side_effect = lambda kind, _: json.dumps({"result": {"panes": [pane]} if kind == "pane" else {"workspaces": []}})
        api.mirror_parent.link.side_effect = lambda attach, panes, groups: groups
        with mock.patch.object(disc, "_builtin_subs"), mock.patch.object(line_status, "annotate"), mock.patch.object(cost, "annotate"), \
                mock.patch.object(usage, "note_live"), mock.patch.object(mirror_docs_index, "by_pane"):
            return disc.build(api)[0][1][0], api.appr.waiting_ask.call_count

    def test_unanswered_question_shows_up_when_herdr_says_idle_or_done(self):
        for status in ("idle", "done"):
            self.assertEqual(self.row(status, True)[0]["status"], "等确认", status)
        self.assertEqual(self.row("done", False)[0]["status"], "做完")

    def test_running_session_is_not_checked(self):
        """在跑的会话记录一直在变，每次都重读太费；提问时它也不会报在跑。"""
        row, checks = self.row("working", True)
        self.assertEqual((row["status"], checks), ("在跑", 0))

