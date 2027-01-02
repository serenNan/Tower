"""agy `/usage` 面板解析（mirror_agy_parse）单测：真面板三层版式、组归属、脏输入。

样本照抄现场面板，不加猜测字段；解析改回「字段和百分比同一行」时会在这里挂掉。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tower_plugins.quota.mirror_agy_quota as aq  # noqa: E402
import tower_plugins.quota.mirror_agy_parse as ap  # noqa: E402

# 真实 `/usage` 面板的版式（照抄现场）：组名一行、字段名一行、进度条+百分比一行、重置时间一行。
SAMPLE = """
  Models & Quota

  Account: who@example.com

GEMINI MODELS
  Models within this group: Gemini 4 Neon, Gemini 4 Hydrogen, Orchestrator (Neon)

  Weekly Limit Remaining
    [███████████████████████████████████████████████░░░] 94.90%
    Refreshes in 167h 9m

  Five Hour Limit Remaining
    [███████████████████████████████████████░░░░░░░░░░░] 87.20%
    Refreshes in 4h 9m

CLAUDE AND GPT MODELS
  Weekly Limit Remaining
    [██████████████████████████████████████████████████] 100.00%
    Quota available

  Five Hour Limit Remaining
    [██████████████████████████████████████████████████] 100.00%
    Quota available

GEMINI 4 ARGON
  For paid Pro plans, Argon quota is separate. Higher Argon quota (included as part of the larger Gemini quota bucket) is available on Ultra plans.

  Gemini 4 Argon Weekly Limit
    [██████████████████████████████████████████████████] 100.00%
    Quota available

  │Within each group, models share a weekly limit and a 5-hour limit. Quota is
  │consumed proportionally to the cost of the tokens. Thus, limits will last
  (1–34 of 38 lines)
"""


class ParseTest(unittest.TestCase):
    def test_three_groups_with_resets(self):
        got = ap.parse_usage(SAMPLE, 1_700_000_000.0)
        self.assertEqual(sorted(got), ["argon", "claude_gpt", "gemini"])
        g = got["gemini"]
        self.assertEqual(g["weekly"]["remaining"], 94.9)
        self.assertEqual(g["weekly"]["used"], 5.1)              # 100 - 剩余，保留两位
        self.assertEqual(g["five_hour"]["remaining"], 87.2)
        self.assertEqual(g["five_hour"]["used"], 12.8)
        self.assertEqual(g["weekly"]["resets_at"] - 1_700_000_000.0, 167 * 3600 + 9 * 60)  # 重置时间在下一行
        self.assertEqual(g["five_hour"]["resets_at"] - 1_700_000_000.0, 4 * 3600 + 9 * 60)
        self.assertEqual(got["claude_gpt"]["weekly"]["remaining"], 100.0)
        self.assertIsNone(got["claude_gpt"]["weekly"]["resets_at"])   # Quota available = 没有重置时间
        self.assertIsNone(got["claude_gpt"]["five_hour"]["resets_at"])
        self.assertEqual(got["argon"]["weekly"]["remaining"], 100.0)

    def test_models_list_mentioning_argon_does_not_steal_gemini_group(self):
        """GEMINI MODELS 下的模型列表若包含 Gemini 4 Argon，不能被误判成切到 argon 组。"""
        text = SAMPLE.replace(
            "Models within this group: Gemini 4 Neon, Gemini 4 Hydrogen, Orchestrator (Neon)",
            "Models within this group: Gemini 4 Neon, Gemini 4 Argon, Gemini 4 Hydrogen",
        )
        got = ap.parse_usage(text, 1_700_000_000.0)
        self.assertEqual(sorted(got), ["argon", "claude_gpt", "gemini"])
        self.assertEqual(got["gemini"]["weekly"]["remaining"], 94.9)
        self.assertEqual(got["gemini"]["five_hour"]["remaining"], 87.2)
        self.assertEqual(got["argon"]["weekly"]["remaining"], 100.0)
        self.assertNotIn("five_hour", got["argon"])

    def test_one_line_per_field_and_minutes(self):
        """字段、百分比、重置时间挤在同一行（旧版/窄屏）也要认。"""
        text = ("GEMINI MODELS Weekly Limit Remaining 94.90% Refreshes in 2h\n"
                "Five Hour Limit Remaining [bar] 87.20% Refreshes in 42m")
        got = ap.parse_usage(text, 1000.0)
        self.assertEqual(got["gemini"]["weekly"]["resets_at"], 1000.0 + 7200)
        self.assertEqual(got["gemini"]["five_hour"]["resets_at"], 1000.0 + 42 * 60)

    def test_ansi_and_garbage(self):
        text = "\x1b[1mGEMINI MODELS\x1b[0m\nWeekly Limit Remaining 88%\nRefreshes in 1d 5h\n"
        got = ap.parse_usage(text, 0.0)
        self.assertEqual(got["gemini"]["weekly"]["remaining"], 88.0)
        self.assertEqual(got["gemini"]["weekly"]["resets_at"], 86400 + 5 * 3600)
        self.assertIsNone(ap.parse_usage("no fields here", 0.0))
        self.assertIsNone(ap.parse_usage("", 0.0))
        self.assertIsNone(ap.parse_usage(None, 0.0))

    def test_out_of_range_percent_is_ignored(self):
        self.assertIsNone(ap.parse_usage("GEMINI MODELS\nWeekly Limit Remaining\n400%", 0.0))

    def test_footer_prose_is_not_a_field(self):
        """面板底部说明行里的 "weekly limit" 不能当字段用。"""
        text = "GEMINI MODELS\nWeekly Limit Remaining\n90%\nmodels share a weekly limit\n50%"
        got = ap.parse_usage(text, 0.0)
        self.assertEqual(got["gemini"]["weekly"]["remaining"], 90.0)
        self.assertEqual(sorted(got["gemini"]), ["weekly"])

    def test_group_for_model(self):
        cases = {"gemini-4-argon-high": "argon", "gemini-pro-orchestrator-g1-pro-medium": "argon",
                 "claude-opus-5-5-high": "claude_gpt", "gpt-oss-120b-medium": "claude_gpt",
                 "gemini-4-neon-low": "gemini", "gemini-3.8-flash-high": "gemini"}
        for model, want in cases.items():
            self.assertEqual(ap.group_for_model(model), want, model)
        self.assertIsNone(ap.group_for_model(""))
        self.assertIsNone(ap.group_for_model(None))



class ReexportTest(unittest.TestCase):
    """采集模块继续从这里导出这两个名字，调用方不用改 import。"""

    def test_names_still_visible(self):
        self.assertIs(aq.parse_usage, ap.parse_usage)
        self.assertIs(aq.group_for_model, ap.group_for_model)


if __name__ == "__main__":
    unittest.main()
