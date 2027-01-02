"""终端输入区解析：原始 Esc 样本、裁切和不可确认的版式。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_draft as draft

RULE = "─" * 40
FOOT = "  [Opus 5.5] │ repo\n  ⏵⏵ auto mode on (shift+tab to cycle)\n"
RESTORED = (Path(__file__).parent / "fixtures/claude_esc_restored_input.txt").read_text()


NAMED = (Path(__file__).parent / "fixtures/claude_named_box.txt").read_text()


GRULE = "─" * 40
GHOSTED = f"{GRULE}\n❯\xa0\x1b[0m\x1b[2m是的，确认，测试过了就合\x1b[0m\n{GRULE}\n  [Opus 5.5] │ repo\n"


class TestInputText(unittest.TestCase):
    def test_dim_suggestion_is_empty_box(self):
        self.assertEqual(draft.input_text(GHOSTED), "")
        self.assertEqual(draft.input_text(GHOSTED.replace("是的，确认，测试过了就合", 'Try "how do I log an error?"')), "")

    def test_typed_text_with_ansi_is_draft(self):
        self.assertEqual(draft.input_text(GHOSTED.replace("\x1b[2m", "")), "是的，确认，测试过了就合")

    def test_named_session_border_is_empty_box(self):
        self.assertEqual(draft.input_text(NAMED), "")

    def test_named_session_border_with_draft(self):
        self.assertEqual(draft.input_text(NAMED.replace("\n❯\n", "\n❯ 旧话\n")), "旧话")

    def test_original_esc_fixture_without_added_top_rule(self):
        self.assertEqual(draft.input_text(RESTORED), "请写一篇三千字的散文，主题是海。")
        self.assertTrue(draft.has_draft(RESTORED))

    def test_confirmed_empty_is_distinct_from_unknown(self):
        for screen in (f"{RULE}\n❯\n{RULE}\n{FOOT}", f"❯\n{RULE}\n{FOOT}"):
            with self.subTest(screen=screen):
                self.assertEqual(draft.input_text(screen), "")
                self.assertFalse(draft.has_draft(screen))
        for screen in (None, "", "读不到终端", "❯ 没有下边框"):
            with self.subTest(screen=screen):
                self.assertIsNone(draft.input_text(screen))
                self.assertFalse(draft.has_draft(screen))

    def test_clipped_top_rule_reads_only_last_prompt(self):
        screen = f"{RULE}\n❯ 以前发过的话\n{RULE}\n助手回答\n❯ 缓存怎么也删了\n{RULE}\n{FOOT}"
        self.assertEqual(draft.input_text(screen), "缓存怎么也删了")

    def test_transcript_rules_and_prompt_are_not_a_live_input_box(self):
        screen = f"{RULE}\n❯ 以前发过的话\n{RULE}\n助手仍在输出回答\n"
        self.assertIsNone(draft.input_text(screen))

    def test_cursor_at_start_does_not_hide_remaining_single_line(self):
        screen = f"{RULE}\n❯ 缓存怎么也删了\n{RULE}\n{FOOT}"
        self.assertEqual(draft.input_text(screen), "缓存怎么也删了")

    def test_multiline_prompt_stays_in_input_region(self):
        screen = f"{RULE}\n❯ 第一行\n  第二行\n{RULE}\n{FOOT}"
        self.assertEqual(draft.input_text(screen), "第一行\n第二行")


if __name__ == "__main__":
    unittest.main()
