"""本地展示按原文（用户明确要求不隐藏）；外发/诊断/匹配键仍脱敏。全部用受控假值，不读真实凭证。"""
import json
import sys
import unittest
from tests.feature_file import needs
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles
import tower_app.features.web.chat.mirror_content as mirror_content
import tower_app.features.web.chat.mirror_diff as mirror_diff
import tower_app.features.web.core.mirror_mask as mirror_mask
import tower_plugins.notify.mirror_push as mirror_push
import tower_app.features.web.home.mirror_summary as mirror_summary

SECRET = "password=TEST_ONLY_hunter2"
TOKEN = "token=TEST_ONLY_abc123"


class DisplayMaskTest(unittest.TestCase):
    def test_display_keeps_text_but_keeps_contract(self):
        for src in (SECRET, TOKEN, "password='a b'", "Authorization: Bearer TEST_ONLY_x"):
            self.assertEqual(mirror_mask.display(src), src)
        self.assertIsNone(mirror_mask.display(None))
        self.assertEqual(mirror_mask.display(""), "")
        self.assertEqual(mirror_mask.display("多行\npassword=TEST_ONLY_v"), "多行\npassword=TEST_ONLY_v")

    def test_mask_still_redacts_for_non_display(self):
        self.assertEqual(mirror_mask.mask(SECRET), "password=***")
        self.assertEqual(mirror_mask.mask(TOKEN), "token=***")

    def test_push_preview_still_masked(self):
        src = Path(mirror_push.__file__).read_text()
        self.assertIn("mask(", src)
        self.assertNotIn("display(", src)

    def test_raw_key_still_masked(self):
        self.assertEqual(mirror_mask.raw_key(SECRET), "password=***")


class DiffRawTest(unittest.TestCase):
    def hunks(self):
        return [{"os": 1, "ns": 1, "lines": [["-", SECRET], ["+", TOKEN], [" ", "ok"]]}]

    def test_env_example_diff_shows_original_lines(self):
        for name in (".env", ".env.example", "config/app.env", "certs/server.pem", "credentials.txt"):
            d = mirror_diff.build(name, self.hunks(), raw=True)
            self.assertFalse(d.get("hidden"), name)
            text = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
            self.assertIn("TEST_ONLY_hunter2", text, name)
            self.assertNotIn("已隐藏", text, name)

    def test_default_build_keeps_old_behavior_for_callers(self):
        d = mirror_diff.build(".env", self.hunks())
        self.assertTrue(d.get("hidden"))

    def test_raw_build_still_counts_and_truncates(self):
        many = [{"os": 1, "ns": 1, "lines": [["+", f"line {i}"] for i in range(600)]}]
        d = mirror_diff.build("big.txt", many, raw=True)
        self.assertTrue(d.get("trunc"))
        self.assertEqual(d["add"], 600)


class ToolDiffRawTest(unittest.TestCase):
    """旧 Edit/Write 与 Codex apply_patch 的工具详情也必须原文（复审第 5 条）。"""

    def test_from_claude_env_example_raw(self):
        tur = {"filePath": ".env.example", "type": "update",
               "structuredPatch": [{"oldStart": 1, "newStart": 1,
                                    "lines": ["-OLD=TEST_ONLY_a", "+NEW=password=TEST_ONLY_hunter2"]}]}
        d = mirror_diff.from_claude("Edit", {"file_path": ".env.example"}, tur, raw=True)  # 展示调用点 mirror_tools.py:144
        self.assertFalse(d.get("hidden"))
        body = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
        self.assertIn("TEST_ONLY_hunter2", body)
        self.assertNotIn("已隐藏", body)

    def test_from_patch_env_raw(self):
        patch = "*** Begin Patch\n*** Update File: .env\n@@\n-OLD=1\n+API_KEY=TEST_ONLY_patchkey\n*** End Patch\n"
        ds = mirror_diff.from_patch(patch, raw=True)  # 展示调用点传 raw=True（mirror_tools.py:176）
        self.assertEqual(len(ds), 1)
        self.assertFalse(ds[0].get("hidden"))
        self.assertIn("TEST_ONLY_patchkey", "\n".join(x[1] for h in ds[0]["hunks"] for x in h["lines"]))

    def test_from_claude_html_still_escaped_downstream(self):
        import tower_app.features.web.chat.mirror_tools_html as mirror_tools_html
        tur = {"filePath": "a.py", "type": "update",
               "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": ["+<script>alert(1)</script>"]}]}
        d = mirror_diff.from_claude("Edit", {"file_path": "a.py"}, tur, raw=True)
        t = {"id": "x", "name": "Edit", "kind": "edit", "arg": "a.py", "diff": d, "status": "ok"}
        markup = mirror_tools_html.tool(t, full=True)
        self.assertNotIn("<script>alert(1)</script>", markup)
        self.assertIn("&lt;script&gt;", markup)


class BubbleRawTest(unittest.TestCase):
    def test_bubble_text_not_masked(self):
        _bid, html = mirror_bubbles._bubble("ai", "助手", TOKEN, "", 0, "w3T:p1")
        self.assertIn("TEST_ONLY_abc123", html)

    def test_html_still_escaped(self):
        _bid, html = mirror_bubbles._bubble("ai", "助手", "<script>alert(1)</script>", "", 0, "w3T:p1")
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_raw_key_matching_unchanged(self):
        self.assertEqual(mirror_bubbles.raw_key(SECRET), "password=***")


class SummaryRawTest(unittest.TestCase):
    def test_ui_summary_keeps_text(self):
        self.assertIn("TEST_ONLY_hunter2", mirror_summary.digest(SECRET))

    def test_cache_key_separates_raw_and_masked(self):
        self.assertNotEqual(mirror_summary.digest(SECRET), mirror_summary.masked_digest(SECRET))
        import hashlib
        self.assertEqual(mirror_summary.cache_key("sum", mirror_summary.digest(SECRET)),
                         "sum:raw:" + hashlib.sha1(mirror_summary.digest(SECRET).encode()).hexdigest())
        self.assertNotEqual(mirror_summary.cache_key("sum", mirror_summary.digest(SECRET)),
                            mirror_summary.cache_key("sum", mirror_summary.masked_digest(SECRET), raw=False))


class SummaryCallerTest(unittest.TestCase):
    """按真实调用路径证明：本地列表用 digest 原文，外发/诊断用脱敏路径。"""

    def test_local_session_list_summary_is_raw(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        src = Path(mirror_sessions.__file__).read_text()
        self.assertIn("mirror_summary.digest(", src)  # 列表摘要走 digest（原文口径）
        self.assertNotIn("mirror_summary.masked_digest(", src)

    def test_enrich_keeps_raw_and_cache_is_separated(self):
        import os
        import tempfile
        import tower_app.features.web.home.mirror_summary as sm
        from pathlib import Path as P
        with tempfile.TemporaryDirectory() as d:
            f = P(d) / "a.jsonl"
            f.write_text("x")
            g = [("T", [{"id": "w1:p1"}])]
            sm._cache.clear()
            sm.enrich(g, lambda p: str(f), lambda p: "最近 token=TEST_ONLY_abc")
            self.assertIn("TEST_ONLY_abc", g[0][1][0]["sum"])
        self.assertEqual(sm.masked_digest("token=TEST_ONLY_abc"), "token=***")
        self.assertNotEqual(sm.cache_key("sum", sm.digest("a")),
                            sm.cache_key("sum", sm.masked_digest("a"), raw=False))

    def test_push_path_never_calls_digest_or_display(self):
        import tower_plugins.notify.mirror_push as mirror_push
        src = Path(mirror_push.__file__).read_text()
        self.assertIn("mask(", src)
        self.assertNotIn("summary.digest", src)
        self.assertNotIn("display(", src)

    def test_activity_and_raw_key_stay_masked(self):
        import tower_app.features.web.chat.mirror_activity as mirror_activity
        src = Path(mirror_activity.__file__).read_text()
        self.assertIn("mask(", src)
        self.assertNotIn("display(", src)
        self.assertEqual(mirror_activity._one_line("token=TEST_ONLY_abc"), "token=***")

    @needs('company')
    def test_company_export_snapshot_masked_but_local_line_raw(self):
        import tower_plugins.company.mirror_company_line as line
        c = {"text": "第一句 token=TEST_ONLY_abc；第二句 token=TEST_ONLY_def", "logs": []}
        self.assertIn("TEST_ONLY_abc", line.line(c))
        self.assertIn("TEST_ONLY_abc", line.details(c)["memo"])
        self.assertNotIn("TEST_ONLY_abc", line.line(c, raw=False))
        self.assertNotIn("TEST_ONLY_abc", line.details(c, raw=False)["memo"])

    @needs('company')
    def test_company_export_snapshot_masks_every_text_field(self):
        """外发快照（推统计中心）：collect 现在给的是原文，export.one 必须把所有文字字段脱敏。"""
        import datetime
        import tower_plugins.company.mirror_company_export as ex
        c = dict(co="东胜 token=TEST_ONLY_co", ball="us", rball="us", stage=2, text="密码: TEST_ONLY_a；其余",
                 next="下一步 token=TEST_ONLY_b", report="r", due=None, since=None,
                 logs=[(datetime.date(2026, 11, 1), "login password=TEST_ONLY_c")],
                 prof=dict(public_now="已接入 password=TEST_ONLY_d", needs="pwd: TEST_ONLY_e"))
        blob = json.dumps(ex.one(c), ensure_ascii=False)
        self.assertNotIn("TEST_ONLY_", blob)


class ContentRawTest(unittest.TestCase):
    def test_content_text_not_masked(self):
        src = Path(mirror_content.__file__).read_text()
        self.assertIn("display(", src)
        self.assertNotIn("text = mask(text)", src)


if __name__ == "__main__":
    unittest.main()
