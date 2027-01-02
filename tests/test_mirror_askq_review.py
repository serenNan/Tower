"""AskUserQuestion 最后确认页；屏幕为推断样本，herdr 全部 mock。"""
import unittest
from unittest import mock

from tests.test_mirror_askq_multi import MULTI, PANE, Q_TOP, Q_SIZE, Q_EXTRA, TWO_Q1, ap, snd
from tests.test_mirror_approve import CLAUDE
from tests.test_mirror_remote import TestPost, srv

REVIEW = """────────────────────────────────────────
←  ☒ Size  ☒ Extras  ✔ Submit  →
Review your answers
 ● Size?
   → Large
 ● Extras?
   → Salt, Chili
Ready to submit your answers?
❯ 1. Submit answers
  2. Cancel
"""
WRAPPED = REVIEW.replace("Submit answers", "Submit\n     answers")


class TestReview(unittest.TestCase):
    def setUp(self):
        self.run = mock.Mock(return_value=mock.Mock(returncode=0))
        for p in (mock.patch.object(ap.subprocess, "run", self.run),
                  mock.patch.object(ap.askq, "pending", return_value=("t1", [Q_SIZE, Q_EXTRA]))):
            p.start()
            self.addCleanup(p.stop)

    def test_review_card_ignores_pending_questions(self):
        for screen in (REVIEW, WRAPPED):
            with self.subTest(screen=screen), mock.patch.object(ap, "read_screen", return_value=screen):
                c = ap.card(PANE)
                self.assertEqual([(o["n"], o["t"]) for o in c["opts"]], [(1, "Submit answers"), (2, "Cancel")])
                self.assertNotIn("qs", c)
                self.assertNotIn("multi", c)
                self.assertTrue(c.get("review"))

    def test_review_keeps_question_round_id(self):
        with mock.patch.object(ap, "read_screen", return_value=REVIEW):
            self.assertEqual(ap.card(PANE).get("id"), "t1")

    def test_submit_and_cancel_send_only_the_corresponding_key(self):
        for screen in (REVIEW, WRAPPED):
            for n in (1, 2):
                with self.subTest(screen=screen, n=n), mock.patch.object(ap, "read_screen", return_value=screen):
                    self.run.reset_mock()
                    self.assertEqual(ap.choose(PANE, n), (202, "已选择"))
                    self.run.assert_called_once_with(["herdr", "pane", "send-keys", PANE["id"], str(n)],
                                                     capture_output=True, text=True, timeout=10)

    def test_review_rejects_stale_question_answers(self):
        with mock.patch.object(ap, "read_screen", return_value=WRAPPED):
            self.assertEqual(snd.submit(PANE, {"answers": [[2], [1, 3]]})[0], 409)
        self.run.assert_not_called()

    def test_screen_changed_or_incomplete_does_not_send(self):
        for screen in ("已经提交", WRAPPED.replace("  2. Cancel\n", ""),
                       WRAPPED.replace("Review your answers\n", ""),
                       WRAPPED.replace("Ready to submit your answers?\n", "")):
            with mock.patch.object(ap, "read_screen", return_value=screen):
                self.assertEqual(ap.choose(PANE, 2)[0], 409)
        self.run.assert_not_called()

    def test_question_page_is_not_review(self):
        with mock.patch.object(ap, "read_screen", return_value=TWO_Q1):
            c = ap.card(PANE)
        self.assertEqual(c["q"], "Size?")
        self.assertEqual(len(c["qs"]), 2)
        self.assertNotIn("review", c)

    def test_old_review_does_not_cover_new_permission(self):
        with mock.patch.object(ap, "read_screen", return_value=REVIEW + "\n" + CLAUDE):
            c = ap.card(PANE)
        self.assertEqual([o["t"] for o in c["opts"]][:1], ["Yes"])
        self.assertIn("rm -rf build", c["q"])
        self.assertNotIn("review", c)

    def test_old_review_does_not_restore_non_answer_options(self):
        with mock.patch.object(ap, "read_screen", return_value=REVIEW + "\n" + MULTI):
            c = ap.card(PANE)
        self.assertTrue(c["multi"])
        self.assertEqual([o["t"] for o in c["opts"]], ["Cheese", "Ham", "Olive", "Egg"])

    def test_old_review_preserves_new_question_round_id(self):
        for screen, qs in ((MULTI, [Q_TOP]), (TWO_Q1, [Q_SIZE, Q_EXTRA])):
            cards = []
            for qid in ("t1", "t2"):
                with mock.patch.object(ap, "read_screen", return_value=REVIEW + "\n" + screen), \
                        mock.patch.object(ap.askq, "pending", return_value=(qid, qs)):
                    cards.append(ap.card(PANE))
            self.assertEqual([c.get("id") for c in cards], ["t1", "t2"])

    def test_old_review_questions_do_not_override_new_question(self):
        with mock.patch.object(ap, "read_screen", return_value=REVIEW + "\n" + MULTI):
            c = ap.card(PANE)  # pending 仍是旧 review 中的 Size / Extras。
        self.assertEqual([o["t"] for o in c["opts"]], ["Cheese", "Ham", "Olive", "Egg"])
        self.assertNotIn("id", c)


class TestReviewPost(TestPost):
    def setUp(self):
        super().setUp()
        self.run = mock.Mock(return_value=mock.Mock(returncode=0))
        for p in (mock.patch.object(srv.sess, "sessions", return_value=[("Tower", [PANE])]),
                  mock.patch.object(ap, "read_screen", return_value=WRAPPED),
                  mock.patch.object(ap.askq, "pending", return_value=("t1", [Q_SIZE, Q_EXTRA])),
                  mock.patch.object(ap.subprocess, "run", self.run)):
            p.start()
            self.addCleanup(p.stop)

    def test_review_submit_and_cancel(self):
        for n in (1, 2):
            self.assertEqual(self.post("/s/w1%3Ap1/choose", '{"n": %d}' % n), (202, "已选择"))
        self.assertEqual([c.args[0] for c in self.run.call_args_list],
                         [["herdr", "pane", "send-keys", "w1:p1", "1"], ["herdr", "pane", "send-keys", "w1:p1", "2"]])
