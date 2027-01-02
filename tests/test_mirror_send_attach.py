"""带图片/附件的发送：图片路径要被终端慢慢转成 [Image #N] 占位，占位出现前按的回车会被吞。
发后读到空输入框不能当已提交；占位晚到要补回车，补不进去如实报没发出。herdr 全部 mock；
画面形态取自 2026-11-20 实机读屏（Claude 会把路径换成 [Image #N] 挪到最前，保留「[附 N 个文件]」）。"""
import itertools
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_draft as draft
import tower_app.features.web.chat.mirror_send as send

RULE = "─" * 40
FOOT = "  [Haiku 5.5] │ tower-send\n  ⏵⏵ bypass permissions on\n"
EMPTY = f"{RULE}\n❯\xa0\n{RULE}\n{FOOT}"
STUCK = f"{RULE}\n❯\xa0[Image #9]回复ok9\n  [附 1 个文件]\n{RULE}\n{FOOT}"
ECHO = f"❯ [Image #9]回复ok9\n  [附 1 个文件]\n⏺ ok9\n{EMPTY}"  # 已提交：对话区多了一条 ❯ 回显
OLD_ECHO = "❯ [Image #3]回复ok9\n  [附 1 个文件]\n⏺ ok9\n"  # 更早发过的同名带图消息，不能当这条的证据
TEXT = "回复ok9\n\n[附 1 个文件]\n/Users/x/.local/uploads/20261120/a.jpg"
BUSY_FOOT = "  [Haiku 5.5] │ tower-send\n  esc to interrupt\n"
BUSY_STUCK = STUCK.replace(FOOT, BUSY_FOOT)
BUSY_EMPTY = EMPTY.replace(FOOT, BUSY_FOOT)
TEXT2 = "回复ok9\n\n[附 2 个文件]\n/Users/x/.local/uploads/20261120/a.jpg\n/Users/x/.local/uploads/20261120/b.jpg"
STUCK2 = STUCK.replace("[Image #9]回复ok9\n  [附 1 个文件]", "[Image #8][Image #9]回复ok9\n  [附 2 个文件]")
LONG = "请把下面这段很长很长的说明逐条核对一遍然后回复ok9"
LONG_TEXT = LONG + "\n\n[附 1 个文件]\n/Users/x/.local/uploads/20261120/a.jpg"
LONG_ECHO = f"❯ [Image #9]{LONG[:25]}\n  {LONG[25:]}\n  [附 1 个文件]\n⏺ ok9\n{EMPTY}"  # 回显行按终端宽度折行
PANE = {"id": "w1:p1", "name": "测试", "agent": "claude", "status": "空闲"}


def run_send(screens, text=TEXT):
    draft._undone.clear()
    draft._sent.clear()
    ok = mock.Mock(returncode=0, stdout="", stderr="")
    seq = itertools.chain(screens, itertools.repeat(screens[-1]))  # 读不完就一直是最后一帧
    with mock.patch.object(send.pb, "_herdr", side_effect=lambda *a: next(seq)), \
            mock.patch.object(send.time, "sleep"), \
            mock.patch.object(send.subprocess, "run", return_value=ok) as run:
        result = send.send(PANE, text)
    calls = [c.args[0][1:] for c in run.call_args_list]
    return result, calls, [c[-1] for c in calls if c[:2] == ["pane", "send-keys"]]


class TestAttachSend(unittest.TestCase):
    def test_late_placeholder_gets_enter_and_is_confirmed(self):
        # 发前空；发后几帧仍空（图片还在处理，回车早被吞）；占位出现、补回车后清空
        result, calls, keys = run_send([EMPTY, EMPTY, EMPTY, EMPTY, STUCK, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, ["Enter"])
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [["agent", "prompt", PANE["id"], TEXT]])  # 文字只发一次

    def test_empty_box_alone_is_not_proof_when_placeholder_arrives_later(self):
        result, _, keys = run_send([EMPTY, EMPTY, EMPTY, STUCK, STUCK, STUCK, STUCK, STUCK])
        self.assertEqual(result[0], 409)  # 补回车也没提交：不能 202
        self.assertIn("没发出", result[1])
        self.assertEqual(keys.count("Enter"), send.ENTERS)

    def test_echo_above_box_confirms_without_extra_enter(self):
        result, _, keys = run_send([EMPTY, EMPTY, ECHO])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, [])

    def test_old_identical_message_is_not_an_echo(self):
        # 发前对话区就有同名旧消息：没新增回显，仍要等占位
        before = OLD_ECHO + EMPTY
        stuck = OLD_ECHO + STUCK
        result, _, keys = run_send([before, before, before, before, stuck, before])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, ["Enter"])

    def test_plain_text_send_unchanged(self):
        result, _, keys = run_send([EMPTY, EMPTY], "只回复ok")
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, [])

    def test_someone_elses_draft_is_left_alone(self):
        other = EMPTY.replace("❯\xa0\n", "❯\xa0Mac 上刚打的字\n")
        result, _, keys = run_send([EMPTY, EMPTY, other])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, [])

    def test_empty_box_never_seen_placeholder_nor_echo_is_504(self):
        result, _, keys = run_send([EMPTY] * 4)  # 8 秒内框一直空、回显也没有：不能报已发送
        self.assertEqual(result[0], 504)
        self.assertIn("未确认", result[1])
        self.assertEqual(keys, [])

    def test_unreadable_box_is_504(self):
        result, _, _ = run_send([EMPTY, "未知版式\n❯ 没有下边框"] * 1)
        self.assertEqual(result[0], 504)

    def test_busy_session_still_gets_enter(self):
        # 会话在跑：被吞的是图片处理期间的回车，占位出现后也要补回车入队
        result, _, keys = run_send([BUSY_EMPTY, BUSY_EMPTY, BUSY_EMPTY, BUSY_STUCK, BUSY_EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, ["Enter"])

    def test_busy_session_stuck_after_enters_is_unsent(self):
        result, _, keys = run_send([BUSY_EMPTY, BUSY_EMPTY] + [BUSY_STUCK] * 6)
        self.assertEqual(result[0], 409)
        self.assertEqual(keys.count("Enter"), send.ENTERS)

    def test_multi_image_box_matches(self):
        result, _, keys = run_send([EMPTY, EMPTY, STUCK2, EMPTY], TEXT2)
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, ["Enter"])

    def test_wrapped_echo_confirms_without_enter(self):
        result, _, keys = run_send([EMPTY, EMPTY, LONG_ECHO], LONG_TEXT)
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, [])

    def test_placeholder_only_box_is_not_ours(self):
        # 消息只有路径行：去掉后为空，框里只剩 [Image #N]（可能是用户自己粘的图），不按回车
        only = EMPTY.replace("❯\xa0\n", "❯\xa0[Image #9]\n")
        result, _, keys = run_send([EMPTY, EMPTY, only], "/Users/x/.local/uploads/20261120/a.jpg")
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, [])

    def test_mixed_with_previous_stuck_message_is_unsent(self):
        # 上一条 504 后占位晚到仍挂着，这条又拼在后面：框里末尾是本条，不能 202，也不替它按回车
        mixed = STUCK.replace("[Image #9]回复ok9\n  [附 1 个文件]", "[Image #8]旧的一条\n  [附 1 个文件][Image #9]回复ok9\n  [附 1 个文件]")
        result, _, keys = run_send([EMPTY, EMPTY, mixed, mixed])
        self.assertEqual(result[0], 409)
        self.assertEqual(keys, [])

    def test_unreadable_box_before_send_still_confirms(self):
        # 发前三次都认不出输入框（忙时重绘瞬间）：旧逻辑直接 202；现在发后照样等占位、补回车
        garbled = "重绘中\n❯ 没有下边框"
        result, _, keys = run_send([garbled, garbled, garbled, EMPTY, EMPTY, STUCK, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys, ["Enter"])

    def test_own_sent_ignores_path_lines(self):
        # 挂着的上一条（框里是占位+原文，没有路径行）下次发送时要认得出是我们的
        draft._sent.clear()
        draft.mark_sent("w1:p1", TEXT)
        self.assertTrue(draft.own_sent("w1:p1", "[Image #9]回复ok9\n  [附 1 个文件]"))
        self.assertFalse(draft.own_sent("w1:p1", "[Image #9]别的字\n  [附 1 个文件]"))


if __name__ == "__main__":
    unittest.main()
