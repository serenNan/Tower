"""pane_gist 的单测: 只测纯函数 gist_text, 不碰真实 herdr。"""
import importlib.util
import pathlib
import unittest
from unittest import mock

_p = pathlib.Path(__file__).resolve().parents[1] / "skills/central-hub/scripts/pane_gist.py"
_spec = importlib.util.spec_from_file_location("pane_gist", _p)
pane_gist = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pane_gist)

SCREEN = """\
⏺ 干完了一件事
  Ran 3 shell commands

※ recap: 在修那个广播 bug，已经定位到行号。 (disable recaps in /config)
                                                     new task? /clear to save 100k tokens
──────────────────────────────────────────────────── #1 件毛体多柜分柜显示 ─
❯
────────────────────────────────────────────────────────────────────────────
  [Sonnet 5] │ jmt-multi git:(worktree-jmt) │  │ ⏱️  6h 54m
  ◐  ██████████ 24% │ ⚡ ██████████ 30% (2h) | 7d: 34%
  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← 4 agents
  ◯ general-purpose  查那个表                                  27s · ↓ 64k tokens
"""


class TestGistText(unittest.TestCase):
    def test_pulls_model_context_uptime(self):
        got = pane_gist.gist_text(SCREEN, 4000)
        self.assertIn("模型=Sonnet 5", got)
        self.assertIn("上下文=24%", got)
        self.assertIn("跑了=6h 54m", got)

    def test_keeps_recap_but_cuts_its_tail(self):
        got = pane_gist.gist_text(SCREEN, 4000)
        self.assertIn("已经定位到行号", got)
        self.assertNotIn("disable recaps", got)
        self.assertNotIn("new task?", got)

    def test_drops_statusbar_separators_and_subagent_rows(self):
        got = pane_gist.gist_text(SCREEN, 4000)
        for noise in ("bypass permissions", "general-purpose", "────", "❯"):
            self.assertNotIn(noise, got)

    def test_much_shorter_than_input(self):
        """存在的意义就是省上下文,压不下来就是白写。"""
        self.assertLess(len(pane_gist.gist_text(SCREEN, 4000)), len(SCREEN) / 2)

    def test_survives_screen_without_recap_or_statusbar(self):
        got = pane_gist.gist_text("就一行普通输出\n", 4000)
        self.assertIn("模型=?", got)
        self.assertIn("就一行普通输出", got)


class TestGist(unittest.TestCase):
    def test_reads_visible_only(self):
        # 默认 recent 会让 herdr 往空闲全屏 claude 会话发滚轮翻历史，画面上滚再回底
        with mock.patch.object(pane_gist.subprocess, "run") as run:
            run.return_value.stdout = SCREEN
            pane_gist.gist("w3M:p3C")
        self.assertEqual(run.call_args[0][0], ["herdr", "pane", "read", "w3M:p3C", "--source", "visible"])


if __name__ == "__main__":
    unittest.main()
