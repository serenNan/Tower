"""mirror_undo 单测：Esc 取回。实测样本（tests/fixtures/claude_esc_restored_input.txt，Haiku 5.5）：刚发出未出输出时 Esc，话回到终端输入框；
已出输出后 Esc，对话里留着、输入框空。输入框里已经是原文（CLI 已回填）时不再补发 esc，只清残留。读屏和 herdr 一律 mock。"""
import json
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.chat.mirror_draft as mirror_draft
import tower_app.features.web.chat.mirror_undo as mu

FX = Path(__file__).parent / "fixtures"
RULE = "─" * 40 + "\n"
RESTORED = (FX / "claude_esc_restored_input.txt").read_text()
EMPTY = "  ⎿  Interrupted · What should Claude do instead?\n\n" + RULE + "❯\n" + RULE + "  [Haiku 5.5] │ lab\n"
TEXT = "请写一篇三千字的散文，主题是海。"
PANE = {"id": "w1:p1", "agent": "claude", "status": "在跑", "name": "x"}


def ran(run):
    return [c[0][0][4:] for c in run.call_args_list]  # herdr pane send-keys <pane> 之后的键


class TestDraftText(unittest.TestCase):
    def test_reads_box_between_last_rules(self):
        self.assertEqual(mirror_draft.draft_text(RESTORED), TEXT)
        self.assertEqual(mirror_draft.draft_text(EMPTY), "")
        self.assertEqual(mirror_draft.draft_text(None), "")
        self.assertEqual(mirror_draft.draft_text("没有横线\n❯ abc"), "")
        self.assertEqual(mirror_draft.draft_text(RULE + "❯ 第一行\n  第二行\n" + RULE), "第一行\n第二行")


class TestUndo(unittest.TestCase):
    def go(self, screens, pane=PANE, text=TEXT, rc=0):
        run = mock.Mock(return_value=mock.Mock(returncode=rc))
        rs = mock.Mock(side_effect=screens) if isinstance(screens, list) else mock.Mock(return_value=screens)
        with mock.patch.object(mu.subprocess, "run", run), mock.patch.object(mu, "read_screen", rs), mock.patch.object(mu.time, "sleep"):
            out = mu.undo(pane, text)
        return out, run

    def test_cli_refilled_text_is_cleared_without_second_esc(self):
        (code, body), run = self.go([RESTORED, RESTORED, EMPTY])
        self.assertEqual((code, json.loads(body)), (200, {"text": TEXT, "restored": True, "stopped": True}))
        self.assertEqual(ran(run), [["ctrl+e", "ctrl+u"]])  # 框里已是原文：不再补发 esc，只清残留

    def test_after_output_text_stays_in_conversation(self):
        (code, body), run = self.go(EMPTY)
        self.assertEqual((code, json.loads(body)), (200, {"text": TEXT, "restored": False, "stopped": True}))
        self.assertEqual(ran(run), [["esc"]])

    def test_claimed_never_sends_esc(self):
        for screens in (EMPTY, [RESTORED, RESTORED, EMPTY]):
            with self.subTest(screens=screens):
                run = mock.Mock(return_value=mock.Mock(returncode=0))
                rs = mock.Mock(return_value=screens) if not isinstance(screens, list) else mock.Mock(side_effect=screens)
                with mock.patch.object(mu.subprocess, "run", run), mock.patch.object(mu, "read_screen", rs), \
                        mock.patch.object(mu.time, "sleep"):
                    code, _ = mu.undo(PANE, TEXT, claimed=True)
                self.assertEqual(code, 200)
                self.assertNotIn(["esc"], ran(run))

    def test_ctrl_u_retries_up_to_3_then_409(self):
        (code, _), run = self.go(RESTORED)
        self.assertEqual(code, 409)
        self.assertEqual(ran(run), [["ctrl+e", "ctrl+u"]] * 3)

    def test_ctrl_u_second_try_ok(self):
        (code, body), run = self.go([RESTORED, RESTORED, RESTORED, EMPTY])
        self.assertEqual(code, 200)
        self.assertEqual(ran(run), [["ctrl+e", "ctrl+u"], ["ctrl+e", "ctrl+u"]])

    def test_other_text_in_box_not_cleared(self):
        other = RESTORED.replace("散文，主题是海", "别的话")
        (code, _), run = self.go(other)
        self.assertEqual(code, 409)
        self.assertEqual(ran(run), [])  # 别人的字：不清、不打断、不发 ctrl+c

    def test_whitespace_wrap_still_matches(self):
        wrapped = RULE + "❯ 请写一篇三千字\n  的散文，主题是海。\n" + RULE
        (code, _), run = self.go([wrapped, wrapped, EMPTY])
        self.assertEqual(code, 200)

    def test_clearing_requires_readable_empty_box(self):
        (code, _), run = self.go([RESTORED, RESTORED, None, None, None])
        self.assertEqual(code, 409)
        self.assertNotIn(["ctrl+c"], ran(run))
        self.assertNotIn(["ctrl+d"], ran(run))

    def test_historical_interrupted_does_not_hide_late_restore(self):
        (code, body), run = self.go([EMPTY, RESTORED, RESTORED, EMPTY])
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["restored"])
        self.assertEqual(ran(run), [["ctrl+e", "ctrl+u"]])  # 读到回填就当已回填处理，不补 esc

    def test_late_restored_input_after_three_empty_frames(self):
        (code, body), run = self.go([EMPTY, EMPTY, EMPTY, RESTORED, RESTORED, EMPTY])
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["restored"])
        self.assertEqual(ran(run), [["ctrl+e", "ctrl+u"]])  # 读到回填就当已回填处理，不补 esc

    def test_unknown_screen_never_reports_success(self):
        (code, _), run = self.go(None)
        self.assertEqual(code, 409)
        self.assertEqual(ran(run), [])  # 认不出屏就先不打断，不盲发 esc

    def test_clear_empty_box_never_sends_keys(self):
        with mock.patch.object(mu, "read_screen", return_value=EMPTY), mock.patch.object(mu, "_keys") as keys:
            self.assertTrue(mu.clear_box("w1:p1"))
        keys.assert_not_called()

    def test_guards(self):
        for pane, text, want in ((None, TEXT, 404), ({**PANE, "agent": "opencode"}, TEXT, 403), ({**PANE, "status": "空闲"}, TEXT, 409),
                                 ({**PANE, "status": "等确认"}, TEXT, 409), (PANE, "", 400), (PANE, "x" * 20001, 400), (PANE, 5, 400)):
            (code, _), run = self.go(EMPTY, pane, text)
            self.assertEqual(code, want, (pane, text[:5] if isinstance(text, str) else text))
            run.assert_not_called()

    def test_esc_failure(self):
        (code, _), run = self.go(EMPTY, rc=1)
        self.assertEqual(code, 502)
        self.assertEqual(run.call_count, 1)


class TestUndoPost(R.TestPost):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [PANE])]),
                  mock.patch.object(mu, "read_screen", return_value=EMPTY),
                  mock.patch.object(mu.time, "sleep"),
                  mock.patch.object(mu.subprocess, "run", return_value=mock.Mock(returncode=0))):
            p.start()
            self.addCleanup(p.stop)
        self.u = "/s/w1%3Ap1/undo"
        self.b = json.dumps({"text": TEXT})

    def test_ok_and_guards(self):
        code, body = self.post(self.u, self.b)
        self.assertEqual((code, json.loads(body)["restored"]), (200, False))
        for kw in ({"token": None}, {"token": "bad"}, {"origin": "http://evil.com"}):
            self.assertEqual(self.post(self.u, self.b, **kw)[0], 403)
        for body in ('{"text": "a", "k": 1}', '{"key": "esc"}', "[]", '{"text"'):
            self.assertEqual(self.post(self.u, body)[0], 400, body)
        self.assertEqual(self.post("/s/w9%3Ap9/undo", self.b)[0], 404)


if __name__ == "__main__":
    unittest.main()
