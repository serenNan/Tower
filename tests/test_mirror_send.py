"""发送/撤销互斥与草稿清理边界；终端读写全部 mock。"""
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_send as send
import tower_app.features.web.chat.mirror_undo as undo

RULE = "─" * 40
EMPTY = f"{RULE}\n❯\n{RULE}\n  [Opus 5.5] │ repo\n"
TEXT = "缓存怎么也删了"
TYPED = EMPTY.replace("❯\n", f"❯ {TEXT}\n")
PANE = {"id": "w1:p1", "name": "测试", "agent": "claude", "status": "在跑"}


class TestClearSafety(unittest.TestCase):
    def clear(self, screens, expected=TEXT):
        with mock.patch.object(undo, "read_screen", side_effect=screens), \
                mock.patch.object(undo.time, "sleep"), \
                mock.patch.object(undo.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            result = undo.clear_box(PANE["id"], expected=expected)
        keys = [call.args[0][4:] for call in run.call_args_list]
        self.assertFalse({"ctrl+c", "ctrl+d"} & {key for call in keys for key in call})
        return result, keys

    def test_changed_draft_before_first_clear_is_not_touched(self):
        result, keys = self.clear([TYPED.replace(TEXT, "Mac 上写的另一句话")])
        self.assertFalse(result)
        self.assertEqual(keys, [])

    def test_changed_draft_that_is_original_prefix_is_not_touched(self):
        # 清理前的首次复核必须完整匹配；不能把用户新写的短句当作清理中间态。
        short = TYPED.replace(TEXT, "缓存")
        result, keys = self.clear([short, EMPTY])
        self.assertFalse(result)
        self.assertEqual(keys, [])

    def test_unknown_after_clear_is_not_confirmed_empty(self):
        result, keys = self.clear([TYPED, None])
        self.assertFalse(result)
        self.assertEqual(keys, [["ctrl+e", "ctrl+u"]])

    def test_multiline_residue_that_cannot_be_cleared_rejects(self):
        screen = EMPTY.replace("❯\n", "❯ 第一行\n  第二行\n")
        result, keys = self.clear([screen] * (undo.TRIES + 1), expected="第一行\n第二行")
        self.assertFalse(result)
        self.assertEqual(keys, [["ctrl+e", "ctrl+u"]] * undo.TRIES)

    def test_empty_or_unknown_never_receives_clear_keys(self):
        for screen, expected in ((EMPTY, True), (None, False)):
            with self.subTest(screen=screen):
                result, keys = self.clear([screen])
                self.assertIs(result, expected)
                self.assertEqual(keys, [])

    def test_only_safe_line_keys_follow_matching_residue(self):
        result, keys = self.clear([TYPED, EMPTY])
        self.assertTrue(result)
        self.assertEqual(keys, [["ctrl+e", "ctrl+u"]])


class TestAmbiguousPrompt(unittest.TestCase):
    def test_quote_or_extra_prompt_cannot_hide_existing_multiline_draft(self):
        # 缩进的引用是续行；多个零缩进提示符有歧义。刚撤回过、又认不出输入框时一个键都不发。
        send.mirror_draft.mark_undo(PANE["id"])
        self.addCleanup(send.mirror_draft._undone.clear)
        for tail in (">", "❯"):
            with self.subTest(tail=tail):
                screen = EMPTY.replace("❯\n", f"❯ {TEXT}\n{tail}\n")
                with mock.patch.object(send.pb, "_herdr", return_value=screen), mock.patch.object(send.time, "sleep"), \
                        mock.patch.object(send.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                    result = send.send(PANE, "换成怎么也删了")
                self.assertEqual(result[0], 409)
                run.assert_not_called()

    def test_readable_multiline_draft_is_never_submitted_as_is(self):
        # 缩进引用读成多行草稿：清不掉就拒发，绝不把旧文按回车发出去
        screen = EMPTY.replace("❯\n", f"❯ {TEXT}\n  >\n")
        with mock.patch.object(send.pb, "_herdr", return_value=screen), mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            result = send.send(PANE, "换成怎么也删了")
        self.assertEqual(result[0], 409)
        self.assertEqual([c.args[0][1:] for c in run.call_args_list if c.args[0][1] == "agent"], [])


class TestPaneSerialization(unittest.TestCase):
    def check_overlap(self, first, second, same_pane):
        entered, release, attempted, done = (threading.Event() for _ in range(4))
        results, errors = [], []
        first_name = "first-esc-test"

        def screen(*args):
            if threading.current_thread().name == first_name and not entered.is_set():
                entered.set()
                if not release.wait(2):
                    raise AssertionError("测试未释放首个请求")
            return EMPTY

        def call(fn, pane, second=False):
            try:
                if second:
                    attempted.set()
                results.append(fn(pane, TEXT))
            except BaseException as exc:
                errors.append(exc)
            finally:
                if second:
                    done.set()

        pane2 = PANE if same_pane else {**PANE, "id": "w1:p2"}
        threads = [threading.Thread(target=call, args=(first, PANE), name=first_name),
                   threading.Thread(target=call, args=(second, pane2, True))]
        with mock.patch.object(send.pb, "_herdr", side_effect=screen), \
                mock.patch.object(undo, "read_screen", side_effect=screen), \
                mock.patch.object(undo.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")):
            try:
                threads[0].start()
                self.assertTrue(entered.wait(1), "首个请求未进入读屏")
                threads[1].start()
                self.assertTrue(attempted.wait(1), "第二个请求未启动")
                if same_pane:
                    self.assertFalse(done.wait(0.05), "同 pane 的请求越过了正在执行的输入操作")
                else:
                    self.assertTrue(done.wait(1), "不同 pane 被不必要地全局阻塞")
            finally:
                release.set()
                for thread in threads:
                    if thread.ident:
                        thread.join(2)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(sorted(code for code, _ in results), [200, 202])

    def test_send_waits_for_same_pane_undo(self):
        self.check_overlap(undo.undo, send.send, same_pane=True)

    def test_undo_waits_for_same_pane_send(self):
        self.check_overlap(send.send, undo.undo, same_pane=True)

    def test_another_pane_send_does_not_wait_for_undo(self):
        self.check_overlap(undo.undo, send.send, same_pane=False)


if __name__ == "__main__":
    unittest.main()


class TestRewindPrefill(unittest.TestCase):
    """pi /tree 回退会把原文 A 预填进终端 composer。用户在网页改成 B 发出去，
    终端必须**只有 B 一次**（不能 A+B），也不能因为终端还是 A 就一律拒绝。"""

    PI = {"id": "w1:p4", "name": "pi 会话", "agent": "pi", "sid": "s1", "status": "空闲"}
    A = "只回答乙两个字"
    PREFILL = EMPTY.replace("❯\n", f"❯ {A}\n")
    EDITED = EMPTY.replace("❯\n", f"❯ {A}B\n")
    B = "B"

    def setUp(self):
        for pid in (self.PI["id"], "another"):
            send.mirror_draft.clear_typed(pid)  # 登记要在用例里 mark_typed，不能放在 run_send 里清

    def run_send(self, screens, text=B, pane=None):
        send.mirror_draft._undone.clear()
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", side_effect=screens), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(pane or self.PI, text)
        return result, [call.args[0][1:] for call in run.call_args_list]

    def test_pi_has_a_box_parser(self):
        """不补 parser，pi 的预填永远没有拦截点。"""
        self.assertIs(send.ai.fact("pi", "input_text"), send.mirror_draft.input_text)

    def test_rewind_prefill_is_recognized_as_ours_and_cleared(self):
        send.mirror_draft.mark_typed(self.PI["id"], self.A, self.PI)
        result, calls = self.run_send([self.PREFILL, self.PREFILL, EMPTY, EMPTY])
        self.assertEqual(result[0], 202)
        keys = [c[:2] for c in calls]
        self.assertIn(["pane", "send-keys"], keys)  # 先清预填
        sent = [c for c in calls if c[0] == "agent"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][-1], self.B)  # 只发 B，绝不发 A+B
        self.assertIsNone(send.mirror_draft.typed(self.PI["id"]))  # 认领用掉即失效

    def test_user_edited_prefill_is_also_ours(self):
        """用户把 A 改写成 A+… 再发：仍属本次回退那坨，可以清。"""
        send.mirror_draft.mark_typed(self.PI["id"], self.A, self.PI)
        self.assertTrue(send.mirror_draft.may_clear(self.PI["id"], self.EDITED.split("❯ ", 1)[1].split("\n")[0], self.PI))

    def test_unknown_terminal_draft_is_cleared_then_new_text_sent(self):
        """来源不明的终端草稿也要让路：清掉再发新文，绝不替它按回车。"""
        send.mirror_draft.mark_typed(self.PI["id"], self.A, self.PI)
        foreign = EMPTY.replace("❯\n", "❯ 别的一句话\n")
        result, calls = self.run_send([foreign, foreign, EMPTY, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual([c[-1] for c in calls if c[:2] == ["pane", "send-keys"]][:2], ["ctrl+e", "ctrl+u"])
        self.assertEqual([c[-1] for c in calls if c[0] == "agent"], [self.B])

    def test_ownership_bound_to_other_session_does_not_change_the_outcome(self):
        """归属登记只影响「能不能清」，不影响「清完必须读回为空」：别人的登记不改变结论。"""
        send.mirror_draft.mark_typed("another", self.A, self.PI)
        result, calls = self.run_send([self.PREFILL] * 12)
        self.assertEqual(result[0], 409)
        self.assertEqual([c for c in calls if c[0] == "agent"], [])

    def test_ownership_is_bound_to_sid_not_just_pane(self):
        send.mirror_draft.mark_typed(self.PI["id"], self.A, self.PI)
        other = dict(self.PI, sid="s2")
        self.assertIsNone(send.mirror_draft.typed(self.PI["id"], other))  # 换了会话就失效

    def test_prefill_only_is_refused_so_nothing_duplicates(self):
        """终端里原样还是 A、清了三轮仍清不掉：不能硬发成 A+B，如实拦下。"""
        send.mirror_draft.mark_typed(self.PI["id"], self.A, self.PI)
        result, calls = self.run_send([self.PREFILL] * 4)  # 发前读 1 次 + 每轮清完复读 1 次
        self.assertEqual(result[0], 409)
        self.assertEqual([c for c in calls if c[0] == "agent"], [])


class TestSubmitConfirm(unittest.TestCase):
    """herdr 写完文字固定等 0.3 秒就回车，长消息时回车会被终端吞掉：发完要读屏确认，没提交就补回车。"""

    def run_send(self, screens, text=TEXT):
        send.mirror_draft._undone.clear()  # 别的用例留下的「刚撤回过」会让发送被拦
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", side_effect=screens), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(PANE, text)
        return result, [call.args[0][1:] for call in run.call_args_list]

    def test_text_left_in_box_gets_one_extra_enter(self):
        result, calls = self.run_send([EMPTY, TYPED, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(calls, [["agent", "prompt", PANE["id"], TEXT], ["pane", "send-keys", PANE["id"], "Enter"]])

    def test_collapsed_paste_placeholder_is_never_auto_submitted(self):
        # 折叠行数对不上（+11 != 3）或夹带别的字：无法确认归属，一律不补 Enter。
        pasted = EMPTY.replace("❯\n", "❯ [Pasted text #1 +11 lines]\n")
        for screens in ([EMPTY, pasted, EMPTY], [EMPTY, pasted, pasted], [EMPTY, pasted]):
            result, calls = self.run_send(screens, text="280000003\n280000004\n\n你看这十票")
            self.assertEqual(result[0], 202)  # Claude 有回执卡兜底，结果仍 202
            self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]], "行数不匹配的折叠稿被盲补了 Enter")

    def test_matching_collapsed_paste_gets_enter_and_reports_409_if_still_stuck(self):
        # Claude 发前空框、发多行正文（3 个换行），发后恰为 [Pasted text #6 +3 lines]：允许补回车。
        text = "第一行\n第二行\n第三行\n第四行"
        pasted = EMPTY.replace("❯\n", "❯ [Pasted text #6 +3 lines]\n")
        result, calls = self.run_send([EMPTY, pasted, EMPTY], text=text)
        self.assertEqual(result[0], 202)
        self.assertEqual(calls, [["agent", "prompt", PANE["id"], text], ["pane", "send-keys", PANE["id"], "Enter"]])
        # 补满 3 次仍卡在输入框：如实报 409 没发出，不假报 202，也不清空多行原文
        result, calls = self.run_send([EMPTY] + [pasted] * 4, text=text)
        self.assertEqual(result[0], 409)
        self.assertIn("回车没按进去", result[1])
        self.assertEqual(calls, [["agent", "prompt", PANE["id"], text]] + [["pane", "send-keys", PANE["id"], "Enter"]] * 3)
        # 折叠标记旁边带用户手打文字：不碰
        mixed = EMPTY.replace("❯\n", "❯ [Pasted text #6 +3 lines] 还有字\n")
        result, calls = self.run_send([EMPTY, mixed], text=text)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_full_text_residue_still_gets_enter(self):
        # 只有能按完整内容校验的明文残留才允许补 Enter（长文也一样，比较的是全文而非前 40 字）
        long_text = "甲" * 60 + "乙" * 5
        typed = EMPTY.replace("❯\n", f"❯ {long_text}\n")
        result, calls = self.run_send([EMPTY, typed, EMPTY], text=long_text)
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"], ["pane", "send-keys"]])
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [["agent", "prompt", PANE["id"], long_text]])

    def test_same_prefix_different_tail_draft_is_not_submitted(self):
        # 前 40 字相同、尾部不同的是别人的新草稿，绝不能当成本条按下去
        head = "请看下这个方案"
        mine = head + "甲" * 60
        foreign = head + "甲" * (40 - len(head)) + "乙" * 40
        self.assertEqual(send._squash(foreign)[:40], send._squash(mine)[:40])  # 旧前缀判定的命门
        other = EMPTY.replace("❯\n", f"❯ {foreign}\n")
        result, calls = self.run_send([EMPTY, other], text=mine)
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_submitted_message_gets_no_extra_key(self):
        result, calls = self.run_send([EMPTY, EMPTY])
        self.assertEqual((result[0], len(calls)), (202, 1))

    def test_someone_elses_new_draft_is_never_submitted(self):
        other = EMPTY.replace("❯\n", "❯ Mac 上刚开始写的另一句\n")
        result, calls = self.run_send([EMPTY, other])
        self.assertEqual((result[0], len(calls)), (202, 1))

    def test_gives_up_after_three_enters_and_never_resends_text(self):
        result, calls = self.run_send([EMPTY, TYPED, TYPED, TYPED, TYPED, EMPTY])
        self.assertEqual(result[0], 409)  # 补满回车仍没提交：如实报没发出（细节见 test_mirror_send_confirm）
        self.assertEqual([c[:2] for c in calls].count(["agent", "prompt"]), 1)
        self.assertEqual([c[-1] for c in calls if c[:2] == ["pane", "send-keys"]][:3], ["Enter"] * 3)

    def test_unreadable_screen_before_send_skips_confirmation(self):
        result, calls = self.run_send([None, None, None])
        self.assertEqual((result[0], len(calls)), (202, 1))
