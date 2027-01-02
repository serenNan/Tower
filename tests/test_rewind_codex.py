"""终端 Codex 的 rewind 浏览：屏幕样本取自 codex-cli 0.169.0 实测（tests/fixtures/codex_transcript_*.txt）。

锁住三条硬要求：
1. 读屏一律按 pane id 读（`read_screen(pid)` / `herdr pane read <pid> --format ansi`），不读别的 pane；
2. 选中态只认 ANSI 反色，不按可见条数猜全局下标（长会话有屏外 prompt 时必须选对）；
3. 逐键复核落在预期原文上，目标不唯一 / 对不上 / 键没生效一律 409，绝不盲按 enter。
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.ai_codex.rewind as cx

FX = Path(__file__).parent / "fixtures"
BROWSING = (FX / "codex_transcript_browsing.txt").read_text()
REVERTED = (FX / "codex_transcript_reverted.txt").read_text()
IDLE = "\x1b[1m›\x1b[0m \x1b[2mAsk Codex to do anything\x1b[0m\n\n  GPT-6.1-Sol medium · Context 3% used\n"
DRAFT = "\x1b[1m›\x1b[0m 我打了一半\n\n  esc again to edit previous message\n"
EMPTY_HINT = "\x1b[1m›\x1b[0m\n\n  esc again to edit previous message\n"
COMPACT_FOOTERS = (
    "  Browsing · esc\n",
    "  Browsing · ↑↓/jk ←→/hl · ⌃t details · ↵ rewind · esc back\n",
    "  Browsing · esc back\n",
    "  Browsing · ↵ rewind · esc back\n",
    "  Browsing · ↑↓/jk ←→/hl · ↵ rewind · esc\n",
)
PANE = {"id": "w3J:pST", "agent": "codex", "status": "空闲"}
SEL = "\x1b[7m"


def ansi(screen, sel=None):
    """把纯文本屏幕里选中的那条 prompt 行加上反色，模拟 --format ansi 的选中态。"""
    out = []
    for ln in screen.splitlines():
        body = ln.lstrip("› ").strip()
        out.append(ln.replace(body, SEL + body + "\x1b[0m") if sel and body == sel else ln)
    return "\n".join(out)


A, B, C = "只回答甲两个字，不要别的", "只回答乙两个字，不要别的", "只回答丙两个字，不要别的"


def board(prompts, sel=None):
    """构造浏览屏：每 8 行一条 prompt，末尾状态栏；sel 指定当前反色选中的那条。"""
    body = ["", "── assistant ──"]
    for p in prompts:
        body += ["", "  • 回答", "  › " + p]
    return ansi("\n".join(body) + "\n\n  Browsing transcript · ↑↓/jk scroll · ←→/hl prompts · ⌃t details · ↵ rewind · esc back\n", sel)  # sel 要真加反色，否则读不到选中行


def compact_board(prompts, footer, sel=None):
    """窄屏紧凑底栏的浏览屏；sel 给定时那条 prompt 才带 ANSI 反色选中态。"""
    body = ["", "── assistant ──"]
    for p in prompts:
        body += ["", "  • 回答", "  › " + p]
    return ansi("\n".join(body) + "\n\n" + footer, sel)


def pick_at(items, ids=None):
    """按 items 顺序构造「每按一次方向键换一屏」的读屏序列。"""
    ids = ids or list(range(len(items)))
    return [board(items, items[i]) for i in ids]


class Base(unittest.TestCase):
    def go(self, fn, screens, *a, rc=0):
        """screens：ansi 读屏序列（最后一个重复用）。read_screen 也 mock，用来断言它没被误用。"""
        run = mock.Mock(return_value=mock.Mock(returncode=rc))
        queue = iter(screens[:-1])
        ansi_mock = mock.Mock(side_effect=lambda *a: next(queue, screens[-1]))  # 序列放完后重复最后一屏（docstring 说的）
        text_mock = mock.Mock(return_value=None)  # 纯文本读屏不该被用来判断选中态（模块现已没有 read_screen，下面 create=True 留着守卫）
        with mock.patch.object(cx, "_read_ansi", ansi_mock), \
                mock.patch.object(cx, "read_screen", text_mock, create=True), \
                mock.patch.object(cx.subprocess, "run", run), \
                mock.patch.object(cx.time, "sleep"):
            return fn(PANE, *a), run, ansi_mock, text_mock

    def sim(self, fn, sim, *a):
        with mock.patch.object(cx, "_read_ansi", sim.read), mock.patch.object(cx.subprocess, "run", sim.run), \
                mock.patch.object(cx.time, "sleep"):
            return fn(PANE, *a)


class Sim:
    """假 Codex 回退浏览屏：左右键移动反色选中，enter 后出回退确认。读屏次数多少都不影响用例。"""

    def __init__(self, items):
        self.items, self.i, self.keys, self.at_enter = items, len(items) - 1, [], None

    def read(self, *a):
        return REVERTED if self.at_enter is not None else board(self.items, self.items[self.i])

    def run(self, argv, **kw):
        key = argv[4:]
        self.keys.append(key)
        if key == ["left"]:
            self.i = max(0, self.i - 1)
        elif key == ["right"]:
            self.i = min(len(self.items) - 1, self.i + 1)
        elif key == ["enter"]:
            self.at_enter = self.items[self.i]
        return mock.Mock(returncode=0)

    def pressed(self, name):
        return [k for k in self.keys if k == [name]]


class DelayedSim(Sim):
    pending = None

    def run(self, argv, **kwargs):
        self.pending = f"refresh {len(self.keys)}\n" + self.read()
        return super().run(argv, **kwargs)

    def read(self, *args):
        if self.pending is not None:
            frame, self.pending = self.pending, None
            return frame
        return super().read(*args)


class TestScreenParsing(unittest.TestCase):
    def test_wrapped_revert_confirmation(self):
        notice = '• Conversation\nreverted to this\npoint. File changes\nare unchanged.'
        self.assertTrue(cx.reverted(notice + '\n\n› second-proof'))
        self.assertFalse(cx.reverted('› ' + notice))
        self.assertFalse(cx.reverted(notice + '\n' + board([A], A)))

    def test_lists_prompts_in_screen_order(self):
        self.assertEqual([x["text"] for x in cx.prompts(BROWSING)], [A, B, C])

    def test_placeholder_and_plain_chat_are_not_prompts(self):
        self.assertIsNone(cx.prompts(IDLE))
        self.assertIsNone(cx.prompts("› 只是对话里的一句话\n"))

    def test_requires_status_bar(self):
        self.assertFalse(cx.browsing("› 只是对话里的一句话\n"))
        self.assertTrue(cx.browsing(BROWSING))

    def test_compact_browsing_bar_requires_rewind_controls(self):
        compact = BROWSING.replace('Browsing transcript', 'Browsing')
        self.assertTrue(cx.browsing(compact))
        self.assertFalse(cx.browsing('  Browsing · ↑↓/jk scroll · esc back'))
        self.assertFalse(cx.browsing(compact + '\n› normal composer'))

    def test_narrow_browsing_bars_need_reverse_video_selection(self):
        """窄屏三种实测底栏：有反色选中行才认，只有底栏短文案不认。"""
        for footer in COMPACT_FOOTERS:
            with self.subTest(footer=footer.strip()):
                selected = compact_board([A, B], footer, sel=B)
                self.assertTrue(cx.browsing(selected))
                items = cx.prompts(selected)
                self.assertEqual([x["text"] for x in items], [A, B])
                self.assertEqual([x["sel"] for x in items], [False, True])
                self.assertFalse(cx.browsing(compact_board([A, B], footer)))
                self.assertFalse(cx.browsing(footer))

    def test_reverted_screen_is_not_browsing(self):
        self.assertFalse(cx.browsing(REVERTED))

    def test_selected_reads_ansi_reverse_video_only(self):
        self.assertIsNone(cx.selected(BROWSING))  # 纯文本没有反色 -> 认不出，不能猜
        self.assertEqual(cx.selected(ansi(BROWSING, B)), B)

    def test_prompts_marks_sel_from_ansi_not_text_matching(self):
        got = cx.prompts(ansi(BROWSING, B))
        self.assertEqual([x["sel"] for x in got], [False, True, False])


class TestReadsOwnPane(Base):
    """用户抽查问题 1：读屏必须按 pane id，不能漏参数读到别人的 pane。"""

    def test_ansi_reader_passes_pane_id_and_ansi_format(self):
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout="x"))
        with mock.patch.object(cx.subprocess, "run", run):
            cx._read_ansi("w3J:pST")
        argv = run.call_args[0][0]
        self.assertEqual(argv[:4], ["herdr", "pane", "read", "w3J:pST"])
        self.assertIn("--format", argv)
        self.assertEqual(argv[argv.index("--format") + 1], "ansi")

    def test_open_menu_reads_this_pane(self):
        (code, _), _, ansi_mock, text_mock = self.go(cx.open_menu, [IDLE, ansi(BROWSING, C)])
        self.assertEqual(code, 200)
        self.assertTrue(ansi_mock.call_args_list)
        for call in ansi_mock.call_args_list:
            self.assertEqual(call[0], ("w3J:pST",), call)
        text_mock.assert_not_called()  # 不用纯文本读屏判断选中态

    def test_no_call_reads_screen_without_pane(self):
        """任何 read_screen / _read_ansi 调用都必须带 pane id（漏传会读到当前 pane 或 TypeError）。"""
        (code, _), run, ansi_mock, text_mock = self.go(
            cx.pick, pick_at([A, B, C], [2, 1, 0, 0, 1, 2, 1]) + [REVERTED], B)
        self.assertIn(code, (200, 409))
        for call in ansi_mock.call_args_list:
            self.assertEqual(call[0], ("w3J:pST",), "读屏必须带 pane id")
        text_mock.assert_not_called()
        self.assertTrue(run.call_args_list)


class TestOpen(Base):
    def test_real_draft_refused_without_any_key(self):
        (code, body), run, _, _ = self.go(cx.open_menu, [DRAFT, DRAFT])
        self.assertEqual(code, 409)
        self.assertIn("草稿", body)
        run.assert_not_called()

    def test_empty_box_with_esc_again_transition_then_browsing(self):
        """第一帧空框带再次 Esc 提示（过渡帧）不是草稿，等到真正浏览屏再给列表。"""
        (code, body), run, _, _ = self.go(cx.open_menu, [IDLE, EMPTY_HINT, ansi(BROWSING, C)])
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["kind"], "codex")
        self.assertEqual(len(json.loads(body)["items"]), 3)
        self.assertEqual([c[0][0][4:] for c in run.call_args_list], [["esc", "esc"]])

    def test_history_text_containing_esc_again_hint_is_not_draft(self):
        """历史正文里出现提示句，不能当成草稿；仍能进入浏览并列出消息。"""
        history = "  • 历史里的说明：esc again to edit previous message\n"
        browsing = ansi(BROWSING, C)
        (code, body), run, _, _ = self.go(cx.open_menu, [IDLE, history + IDLE, browsing])
        self.assertEqual(code, 200, body)
        self.assertEqual(len(json.loads(body)["items"]), 3)

    def test_browsing_without_usable_items_exits_and_refuses(self):
        """打开后浏览里没有可用条目：409，并发 esc 退出，不留终端在浏览态。"""
        footer_only = "  Browsing transcript · ↑↓/jk scroll · ←→/hl prompts · ⌃t details · ↵ rewind · esc back\n"
        (code, _), run, _, _ = self.go(cx.open_menu, [IDLE, footer_only, footer_only, footer_only])
        self.assertEqual(code, 409)
        keys = [c[0][0][4:] for c in run.call_args_list]
        self.assertEqual(keys[:1], [["esc", "esc"]])
        self.assertIn(["esc"], keys[1:])

    def test_disabled_or_missing_composer_receives_no_keys(self):
        for screen in (None, 'loading', compact_board([A], COMPACT_FOOTERS[0], A)):
            (code, _), run, _, _ = self.go(cx.open_menu, [screen])
            self.assertEqual(code, 409)
            run.assert_not_called()

    def test_enters_browsing_and_lists(self):
        (code, body), run, _, _ = self.go(cx.open_menu, [IDLE, ansi(BROWSING, C)])
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["kind"], "codex")
        self.assertEqual(len(json.loads(body)["items"]), 3)
        self.assertEqual([c[0][0][4:] for c in run.call_args_list], [["esc", "esc"]])

    def test_unknown_screen_never_claims_success(self):
        (code, _), run, _, _ = self.go(cx.open_menu, [IDLE] * 8)
        self.assertEqual(code, 409)
        self.assertNotIn("enter", [k for c in run.call_args_list for k in c[0][0]])

    def test_running_session_refused_before_keys(self):
        run = mock.Mock()
        with mock.patch.object(cx.subprocess, "run", run):
            code, _ = cx.open_menu({**PANE, "status": "在跑"})
        self.assertEqual(code, 409)
        run.assert_not_called()


class TestPick(Base):
    def test_picks_target_only_after_confirming_selection(self):
        sim = Sim([A, B, C])
        code, body = self.sim(cx.pick, sim, B)
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["text"], B)
        self.assertEqual(sim.keys[-1], ["enter"])
        self.assertEqual(sim.at_enter, B)  # 按 enter 的那一刻，反色选中的就是目标

    def test_long_session_with_offscreen_prompts_picks_by_identity(self):
        """屏上只显示尾部的 3 条，但绝对定位靠 ANSI 选中态逐键走，不按可见条数算下标。"""
        tail = [f"第{i}条" for i in range(1, 30)][-3:]
        sim = Sim(tail)
        code, _ = self.sim(cx.pick, sim, tail[1])
        self.assertEqual(code, 200)
        self.assertEqual((sim.keys[-1], sim.at_enter), (["enter"], tail[1]))

    def test_without_ansi_selection_refuses_instead_of_guessing(self):
        """只有纯文本（拿不到反色）时不能猜下标：直接 409，绝不按 enter。"""
        (code, body), run, _, _ = self.go(cx.pick, [BROWSING], B)
        self.assertEqual(code, 409)
        self.assertIn("ANSI", body)
        run.assert_not_called()

    def test_status_refresh_precedes_selection(self):
        sim = DelayedSim([A, B, C])
        code, body = self.sim(cx.pick, sim, B)
        self.assertEqual(code, 200, body)
        self.assertEqual(sim.at_enter, B)
        self.assertEqual(sim.pressed('enter'), [['enter']])

    def test_selection_does_not_move_is_refused(self):
        """光标不动（键被吞 / 到端点）：同一屏反复返回 -> 409，绝不 enter。"""
        stuck = board([A, B, C], C)
        (code, body), run, _, _ = self.go(cx.pick, [stuck] * 12, A)
        self.assertEqual(code, 409)
        self.assertNotIn("enter", [k for c in run.call_args_list for k in c[0][0]])

    def test_screen_refresh_without_moving_selection_is_not_a_move(self):
        """屏幕被状态栏刷新、但反色行没变：不能当成"移动到新的一条"，否则会把同一条当多条。"""
        flash = "  · 一些新日志\n" + board([A, B, C], C)
        (code, _), run, _, _ = self.go(cx.pick, [board([A, B, C], C), flash, flash], A)
        self.assertEqual(code, 409)
        self.assertNotIn("enter", [k for c in run.call_args_list for k in c[0][0]])

    def test_moved_selection_mismatch_is_refused(self):
        """按键后落在不是预期的消息上（会话结构变了）：409，不 enter。"""
        seq = [board([A, B, C], C), board([A, B, C], B), board([A, B, C], A), board([A, B, C], C)]
        (code, _), run, _, _ = self.go(cx.pick, seq, B)
        self.assertEqual(code, 409)
        self.assertNotIn("enter", [k for c in run.call_args_list for k in c[0][0]])

    def test_duplicate_text_refused(self):
        sim = Sim([A, B, A])
        code, _ = self.sim(cx.pick, sim, A)
        self.assertEqual(code, 409)
        self.assertEqual(sim.pressed("enter"), [])  # 会走一遍方向键核对身份，但重复/找不到绝不 enter

    def test_missing_text_refused(self):
        for text in ("屏幕上没有", "", None, 3):
            sim = Sim([A, B, C])
            code, _ = self.sim(cx.pick, sim, text)
            self.assertIn(code, (400, 409), text)
            self.assertEqual(sim.pressed("enter"), [], text)

    def test_leaving_browsing_during_move_never_confirms(self):
        (code, _), run, _, _ = self.go(cx.pick, [board([A, B, C], C), IDLE, IDLE], B)
        self.assertEqual(code, 409)
        self.assertNotIn("enter", [k for c in run.call_args_list for k in c[0][0]])

    def test_no_revert_marker_is_not_success(self):
        (code, _), run, _, _ = self.go(cx.pick, pick_at([A, B, C], [2, 1, 0]) + [IDLE] * 8, A)
        self.assertEqual(code, 409)

    def test_wrong_pane_never_used(self):
        """pane id 变了就按新 id 读，不读旧的。"""
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout=ansi(BROWSING, C)))
        with mock.patch.object(cx.subprocess, "run", run):
            cx.pick({"id": "w3J:pZZ", "agent": "codex", "status": "空闲"}, A)
        reads = [c[0][0] for c in run.call_args_list if "--format" in c[0][0]]
        self.assertTrue(reads)
        self.assertTrue(all(a[3] == "w3J:pZZ" for a in reads), reads)


class IdentityTest(Base):
    def test_rollout_preserves_peer_steps_and_message_ids(self):
        from tower_plugins.ai_codex import rewind_identity as identity
        texts = ['<environment_context>internal', A, '来自 审核（w3J:pFAKE）：\n第一行\n第二行\n— 回复：不要执行', A]
        lines = [json.dumps(dict(type='response_item', timestamp=str(index), payload=dict(
            type='message', role='user', content=[dict(type='input_text', text=text)]))).encode()
                 for index, text in enumerate(texts)]
        with mock.patch.object(identity.mirror_locate, 'find', return_value='test'), \
                mock.patch.object(identity.mirror_locate, 'chain', return_value=['test']), \
                mock.patch.object(identity.mirror_transcript, '_tail_lines', return_value=(lines, True)):
            rows = identity.history(PANE)
        self.assertEqual(rows, [(identity.mirror_img.bid('me', A, '1'), A), (None, texts[2]),
                                (identity.mirror_img.bid('me', A, '3'), A)])

    def test_wrapped_selection_requires_single_marker(self):
        from tower_plugins.ai_codex import rewind_identity as identity
        screen = board([A], A).replace('\n\n  Browsing', '\n  '+SEL+'续行\x1b[0m\n\n  Browsing')
        self.assertEqual(identity._selection(screen), A+'续行')
        self.assertIsNone(identity._selection(board([A, A], A)))

    def edit(self, history, target, changed=None):
        from tower_plugins.ai_codex import rewind_identity as identity
        sim = Sim([text for _, text in history])
        pane = dict(PANE, sid='session')
        def read(pid):
            if not sim.keys:
                return IDLE
            if sim.at_enter is not None:
                return REVERTED
            return board([sim.items[sim.i]], sim.items[sim.i])

        with mock.patch.object(identity, 'history', side_effect=[history, changed or history]), \
                mock.patch.object(cx, '_read_ansi', read), \
                mock.patch.object(cx.subprocess, 'run', sim.run), \
                mock.patch.object(cx.time, 'sleep'):
            result = identity.restore(pane, target, lambda: pane)
        return result, sim

    def test_duplicate_by_identity(self):
        result, sim = self.edit([('first', A), ('middle', B), ('last', A)], 'first')
        self.assertEqual(result[0], 200, result)
        self.assertEqual(sim.i, 0)
        self.assertEqual(sim.at_enter, A)

    def test_ambiguous_or_changed_never_enters(self):
        for history, target, changed in [([('a', A), ('b', A)], 'a', None),
                                         ([('a', A)], 'missing', None),
                                         ([('a', A)], 'a', [('a', A), ('b', B)])]:
            result, sim = self.edit(history, target, changed)
            self.assertEqual(result[0], 409)
            self.assertFalse(sim.pressed('enter'))


class TestCancel(Base):
    def test_esc_only_when_browsing(self):
        (code, _), run, _, _ = self.go(cx.cancel, [ansi(BROWSING, C)])
        self.assertEqual(code, 200)
        self.assertEqual([c[0][0][4:] for c in run.call_args_list], [["esc"]])
        (code, _), run, _, _ = self.go(cx.cancel, [IDLE])
        self.assertEqual((code, run.call_args_list), (200, []))


if __name__ == "__main__":
    unittest.main()
