"""发送绝对优先（清掉终端旧草稿再发新消息）+ 四端 Esc 取回。

锁住用户定的口径：
1. 读得出输入框、终端不是确认框/选单/未知状态时，发送前先清空旧草稿并复读为空，再发新消息一次；
   清空后读回不空（或读回未知）就 409，绝不补回车、绝不拼接、绝不在旧文上叠新字。
2. Codex composer 首行空、续行有字不能被当成空框。
3. Esc 取回支持 claude/codex/pi/agy：CLI 已回填原文时只清残留（不再发 esc），已开始生成时只停止；
   终端是别的字一律 409 且不清。herdr 一律 mock。
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_draft as draft
import tower_plugins.ai_codex.switch as cx
import tower_app.features.web.chat.mirror_undo as mu
import tower_app.features.web.chat.mirror_send as send

RULE = "─" * 40
TEXT = "新的一句话"
OLD = "别处留下的旧草稿"
EMPTY = f"{RULE}\n❯\n{RULE}\n  [Opus 5.5] │ repo\n"
TYPED = EMPTY.replace("❯\n", f"❯ {OLD}\n")
CODEBOX_EMPTY = "\x1b[1m›\x1b[0m \x1b[2mAsk Codex to do anything\x1b[0m\n"
CODEBOX_OLD = "\x1b[1m›\x1b[0m 别处留下的旧草稿\n"
BG = "\x1b[48;2;26;27;30m"
LIVE_EMPTY = ("\x1b[0m\x1b[1m" + BG + "›\x1b[0m" + BG + " \x1b[0m\x1b[2m" + BG
              + "Ask Codex to do anything\x1b[0m\x1b[0m\n\n"
              "  gpt-6.3-astra medium · Tower · main · Context 35% used\n"
              "  ← for agents · ? for shortcuts    ⚠ 3 warnings · f2 to view\n")
LIVE_OLD = "\x1b[0m\x1b[1m" + BG + "›\x1b[0m" + BG + f" {OLD}\x1b[0m\x1b[0m\n\n" + "  gpt-6.3-astra medium · Tower · main · Context 35% used\n"
LIVE_NARROW = ("\x1b[0m\x1b[1m" + BG + "›\x1b[0m" + BG + f" {OLD}\x1b[0m\x1b[0m\n\n"
               "  gpt-6.3-astra medium · Tower · main · Context\n"
               "  35% used · weekly 12% left · Main\n"
               "  ← for agents · ? for shortcuts\n")


def lined(n):
    """n 行多行草稿（一行一个字）：ctrl+e/ctrl+u 一轮只清一行，行数越多越考轮次。"""
    return f"{RULE}\n❯ 第1行\n" + "".join(f"  第{i}行\n" for i in range(2, n + 1)) + f"{RULE}\n  [Opus 5.5] │ repo\n"


AGY_RULE = "─" * 64
AGY_EMPTY = f"{AGY_RULE}\n>\n{AGY_RULE}\n"
AGY_OLD = f"{AGY_RULE}\n> {OLD}\n{AGY_RULE}\n"
PANE = {"id": "w1:p1", "name": "测试", "agent": "claude", "status": "在跑", "sid": "s1"}
PANES = {
    "claude": PANE,
    "pi": {**PANE, "id": "w1:p2", "agent": "pi"},
    "agy": {**PANE, "id": "w1:p3", "agent": "agy"},
    "codex": {**PANE, "id": "w1:p4", "agent": "codex"},
}


def feed(screens):
    """读屏按顺序给，用完一直给最后一个（发后复读要读很多次）。"""
    last = screens[-1]
    return mock.Mock(side_effect=lambda *a, **k: screens.pop(0) if len(screens) > 1 else last)


def keys(calls):
    return [k for c in calls if c[:2] == ["pane", "send-keys"] for k in c[3:]]


def prompts(calls):
    return [c for c in calls if c[:2] == ["agent", "prompt"]]


class TestSendAfterClearingDraft(unittest.TestCase):
    """发送绝对优先：旧草稿先清掉、复读为空，再发新消息一次。"""

    def run_send(self, screens, text=TEXT, pane=None):
        draft._undone.clear()
        draft._sent.clear()
        draft.clear_typed(PANE["id"])
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", feed(list(screens))), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(pane or PANE, text)
        return result, [c.args[0][1:] for c in run.call_args_list]

    def test_foreign_draft_is_cleared_then_new_text_sent_once(self):
        result, calls = self.run_send([TYPED, TYPED, EMPTY, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls)[:2], ["ctrl+e", "ctrl+u"])
        sent = prompts(calls)
        self.assertEqual(len(sent), 1, sent)
        self.assertEqual(sent[0][-1], TEXT)  # 只发新文，绝不 A+B
        self.assertEqual(keys(calls).count("Enter"), 0)  # 不给旧文补回车

    def test_clear_readback_still_has_text_means_no_send(self):
        result, calls = self.run_send([TYPED] * 12)
        self.assertEqual(result[0], 409)
        self.assertEqual(prompts(calls), [])
        self.assertEqual(keys(calls).count("Enter"), 0)

    def test_unreadable_after_clear_means_no_send(self):
        result, calls = self.run_send([TYPED, TYPED, None, None, None, None])
        self.assertEqual(result[0], 409)
        self.assertEqual(prompts(calls), [])

    def test_pending_confirmation_with_visible_draft_blocks_keys(self):
        result, calls = self.run_send([TYPED, TYPED, EMPTY], pane=dict(PANE, status="等确认"))
        self.assertEqual((result[0], calls), (409, []))

    def test_confirmation_prompt_is_never_cleared(self):
        confirm = TYPED + "  ❯ 1. Yes\n    2. No\n"
        draft._undone.clear()
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", return_value=confirm), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(dict(PANE, status="等确认"), TEXT)
        self.assertEqual(result[0], 409)
        self.assertEqual([c.args[0][1:] for c in run.call_args_list], [])

    def test_readable_box_inside_confirmation_prompt_is_never_cleared(self):
        """底部还能读出输入框（框底下就是选单）也不能清：清键会误选待确认的回答。"""
        confirm = TYPED + "  ❯ 1. Yes\n    2. No\n" + f"{RULE}\n"
        draft._undone.clear()
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", return_value=confirm), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(PANE, TEXT)
        self.assertEqual(result[0], 409)
        self.assertEqual([c.args[0][1:] for c in run.call_args_list], [])

    def test_nine_line_draft_is_cleared_then_only_new_text_sent(self):
        """9 行旧稿：按实际行数给足轮次一路清到空，只发一次新文、不给旧稿补回车。"""
        screens = [lined(9)] * 2 + [lined(n) for n in range(8, 0, -1)] + [EMPTY]
        result, calls = self.run_send(screens)
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls).count("ctrl+u"), 9)  # 9 轮清完 9 行
        sent = prompts(calls)
        self.assertEqual(len(sent), 1, sent)
        self.assertEqual(sent[0][-1], TEXT)
        self.assertEqual(keys(calls).count("Enter"), 0)

    def test_draft_stuck_while_clearing_never_submits(self):
        """清到一半卡住（读回不降）：不补回车、不发新文，提示在 Tower 重试。"""
        result, calls = self.run_send([lined(9)] * 2 + [lined(8)] * 10)
        self.assertEqual(result[0], 409)
        self.assertEqual(prompts(calls), [])
        self.assertEqual(keys(calls).count("Enter"), 0)
        self.assertIn("请勿按回车", result[1])
        self.assertIn("Tower", result[1])

    def test_oversized_draft_is_refused_before_any_key(self):
        """行数超过安全上限：发键前就拒，一个清键都不发。"""
        result, calls = self.run_send([lined(60)] * 3)
        self.assertEqual(result[0], 409)
        self.assertEqual(keys(calls), [])
        self.assertEqual(prompts(calls), [])

    def test_every_runtime_clears_before_send(self):
        for agent, pane in PANES.items():
            with self.subTest(agent=agent):
                fill, empty = {"codex": (CODEBOX_OLD, CODEBOX_EMPTY), "agy": (AGY_OLD, AGY_EMPTY)}.get(
                    agent, (TYPED, EMPTY))
                screens = [fill, fill, empty, empty]
                result, calls = self.run_send(screens, pane=pane)
                self.assertEqual(result[0], 202, (agent, result))
                self.assertEqual(keys(calls)[:2], ["ctrl+e", "ctrl+u"], agent)
                self.assertEqual(len(prompts(calls)), 1, agent)


class TestCodexLiveComposerSend(unittest.TestCase):
    """线上版式（输入框带背景、状态行带 Context）下发信必须放行：空框直接发，真旧稿清掉后发。"""

    def run_send(self, screens):
        draft._undone.clear()
        draft._sent.clear()
        draft.clear_typed(PANES["codex"]["id"])
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", feed(list(screens))), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(PANES["codex"], TEXT)
        return result, [c.args[0][1:] for c in run.call_args_list]

    def test_live_empty_box_sends_without_clearing(self):
        result, calls = self.run_send([LIVE_EMPTY] * 4)
        self.assertEqual(result[0], 202, result)
        self.assertEqual(keys(calls), [])
        self.assertEqual(len(prompts(calls)), 1, prompts(calls))

    def test_live_old_draft_is_cleared_then_new_text_sent(self):
        result, calls = self.run_send([LIVE_OLD, LIVE_OLD, LIVE_EMPTY, LIVE_EMPTY])
        self.assertEqual(result[0], 202, result)
        self.assertEqual(keys(calls)[:2], ["ctrl+e", "ctrl+u"])
        sent = prompts(calls)
        self.assertEqual([s[-1] for s in sent], [TEXT])


class TestCodexComposerLines(unittest.TestCase):
    """Codex 输入框按整块读：首行空不代表空框。"""

    def test_continuation_line_counts_as_draft(self):
        screen = "\x1b[0m\x1b[1m›\x1b[0m\n  \x1b[1m续行上的字\x1b[0m\n"
        self.assertEqual(cx.input_text(screen), "续行上的字")

    def test_placeholder_and_real_draft_still_work(self):
        self.assertEqual(cx.input_text(CODEBOX_EMPTY), "")
        self.assertEqual(cx.input_text(CODEBOX_OLD), "别处留下的旧草稿")

    def test_footer_is_not_swallowed_into_draft(self):
        foots = ("  ← for agents · ? for shortcuts\n  GPT-6-Sol medium · proj · main · Context 3% used · weekly 41% left · Main\n",
                 "  GPT-6.1-Sol medium · weekly 32% left\n  tab to queue message\n",
                 "  GPT-6.1-Sol medium · weekly 32% left\n  esc to interrupt\n",
                 "  esc again to edit previous message\n",
                 "  Browsing transcript · ↑↓/jk scroll · ←→/hl prompts · ⌃t details · ↵ rewind · esc back\n")
        for foot in foots:
            with self.subTest(foot=foot.strip()[:24]):
                self.assertEqual(cx.input_text(CODEBOX_OLD + foot), "别处留下的旧草稿")
        self.assertEqual(cx.input_text("›\n  tab to queue message\n"), "")  # 只有提示行、没有字 = 空框

    def test_live_status_row_is_not_draft(self):
        """线上真实版式：灰色占位字下面的状态行（无背景、非 dim）绝不能被读成草稿，否则发送前被当旧稿清、一律 409。"""
        self.assertEqual(cx.input_text(LIVE_EMPTY), "")
        self.assertEqual(cx.input_text(LIVE_OLD), OLD)

    def test_context_in_real_continuation_is_preserved(self):
        self.assertEqual(cx.input_text(f"{BG}›\x1b[0m\n\n  笔记 · Context 示例\n"), "笔记 · Context 示例")

    def test_live_status_row_without_weekly_percent_is_not_draft(self):
        """底栏没有 weekly 段（新版式只有 Context）时同样要断在状态行。"""
        self.assertEqual(cx.input_text(LIVE_EMPTY.replace("\n\n", "\n")), "")

    def test_narrow_status_row_wrapped_over_two_lines_is_not_draft(self):
        """窄屏状态行折行：第一行只有「· Context」，续行「35% used · weekly 12% left · Main」都不算草稿。"""
        self.assertEqual(cx.input_text(LIVE_NARROW), OLD)

    def test_queued_message_hints_are_not_draft(self):
        """排队提示（Press ↑ to edit queued messages / tab to queue message）不进草稿正文。"""
        for foot in ("  Press ↑ to edit queued messages\n", "  tab to queue message\n",
                     "  Press ↑ to edit queued messages · tab to queue message\n"):
            with self.subTest(foot=foot.strip()):
                self.assertEqual(cx.input_text(CODEBOX_OLD + foot), "别处留下的旧草稿")


class TestEscReclaim(unittest.TestCase):
    """四端 Esc 取回：CLI 已回填只清残留，已在生成只停止，别人的字不动。"""

    def go(self, screens, pane=PANE, text=TEXT, claimed=False, rc=0):
        run = mock.Mock(return_value=mock.Mock(returncode=rc))
        with mock.patch.object(mu.subprocess, "run", run), mock.patch.object(mu, "read_screen", feed(list(screens))), \
                mock.patch.object(mu.time, "sleep"):
            out = mu.undo(pane, text, claimed=claimed)
        return out, [c[0][0][1:] for c in run.call_args_list]  # 每条 herdr 命令去掉 herdr 前缀

    def test_cli_refilled_before_starting_only_clears_residue(self):
        refilled = TYPED.replace(OLD, TEXT)
        (code, body), run = self.go([refilled, refilled, EMPTY])
        self.assertEqual((code, json.loads(body)["restored"]), (200, True))
        self.assertEqual(keys(run), ["ctrl+e", "ctrl+u"])  # 不再补发 esc
        self.assertEqual(json.loads(body)["text"], TEXT)

    def test_claimed_never_sends_esc_even_when_running(self):
        refilled = TYPED.replace(OLD, TEXT)
        (code, body), run = self.go([refilled, refilled, EMPTY], claimed=True)
        self.assertEqual((code, json.loads(body)["restored"]), (200, True))
        self.assertEqual(keys(run), ["ctrl+e", "ctrl+u"])

    def test_started_generating_only_stops(self):
        (code, body), run = self.go([EMPTY], claimed=True)
        self.assertEqual((code, json.loads(body)["restored"]), (200, False))
        self.assertEqual(keys(run), [])

    def test_every_runtime_is_supported(self):
        boxes = {"codex": (f"› {TEXT}\n", "›\n"),
                         "agy": (f"{AGY_RULE}\n> {TEXT}\n{AGY_RULE}\n", AGY_EMPTY)}
        for agent, pane in PANES.items():
            with self.subTest(agent=agent):
                filled, empty = boxes.get(agent, (TYPED.replace(OLD, TEXT), EMPTY))
                (code, body), run = self.go([filled, empty], pane=pane, claimed=True)
                self.assertEqual(code, 200, (agent, code, body))
                self.assertEqual(json.loads(body)["text"], TEXT)

    def test_foreign_draft_is_never_cleared(self):
        other = TYPED.replace(OLD, "别的话")
        (code, _), run = self.go([other, other], claimed=True)
        self.assertEqual(code, 409)
        self.assertEqual(keys(run), [])

    def test_unknown_status_still_allowed_without_keys(self):
        (code, body), run = self.go([TYPED.replace(OLD, TEXT)] * 2 + [EMPTY], claimed=True, pane=dict(PANE, status="空闲"))
        self.assertEqual(code, 200, body)
        self.assertEqual(keys(run), ["ctrl+e", "ctrl+u"])


if __name__ == "__main__":
    unittest.main()
