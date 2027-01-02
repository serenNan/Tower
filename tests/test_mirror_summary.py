import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import os, tempfile, time
import tower_app.features.web.home.mirror_summary as sm  # noqa: E402


class TestSummary(unittest.TestCase):
    def test_ago(self):
        n = 10000
        for d, want in ((5, "刚刚"), (180, "3 分钟前"), (7200, "2 小时前"), (3 * 86400, "3 天前")):
            self.assertEqual(sm.ago(n - d, n), want)

    def test_digest_cut_raw_and_masked_digest(self):
        self.assertEqual(sm.digest("a\n\n b  c"), "a b c")
        self.assertEqual(sm.digest("字" * 41), "字" * 40 + "…")
        self.assertEqual(sm.digest("字" * 40), "字" * 40)
        self.assertIn("hunter2", sm.digest("密码：hunter2"))  # 本地展示摘要按原文
        self.assertNotIn("hunter2", sm.masked_digest("密码：hunter2"))  # 外发/诊断口径仍脱敏

    def test_digest_drops_bold_and_code_marks_before_cutting(self):
        for text, want in (("**两处都修好、合并重启过了。**\n\n- **验证**：`a.py` 过了", "两处都修好、合并重启过了。 - 验证：a.py 过了"),
                           ("先说 **English 加粗**，再说别的", "先说 English 加粗，再说别的"),
                           ("**" + "字" * 41 + "**", "字" * 40 + "…"), ("先" + "字" * 35 + " **Bold words go past the cut**", "先" + "字" * 35 + " Bo" + "l…"),
                           ("**两处都修好了，\n合并重启过了。**", "两处都修好了， 合并重启过了。"), ("结论：**Fixed the\nbug**，已过", "结论：Fixed the bug，已过"),
                           ("只改了 **.md", "只改了 **.md"), ("密码 ****** 和 2**10、def f(**kwargs)", "密码 ****** 和 2**10、def f(**kwargs)")):
            with self.subTest(text=text):
                self.assertEqual(sm.digest(text), want)

    def test_enrich_and_cache(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.jsonl")
            Path(f).write_text("x")
            calls = []
            last = lambda p: calls.append(p) or "最近一句 token=abc"
            g = [("一号", [{"id": "w1:p1"}, {"id": "w1:p2"}])]
            sm._cache.clear()
            sm.enrich(g, lambda p: f if p["id"] == "w1:p1" else None, last)
            a, b = g[0][1]
            self.assertEqual((a["sum"], a["ago"]), ("最近一句 token=abc", "刚刚"))  # 本地列表摘要按原文
            self.assertEqual((b["sum"], b["ago"]), ("", ""))
            sm.enrich(g, lambda p: f if p["id"] == "w1:p1" else None, last)
            self.assertEqual(len(calls), 1)  # 文件没变不重读
            Path(f).write_text("xy")
            os.utime(f, (time.time() + 5, time.time() + 5))
            sm.enrich(g, lambda p: f if p["id"] == "w1:p1" else None, last)
            self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
