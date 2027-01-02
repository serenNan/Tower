import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import tower_app.features.web.chat.mirror_diff as md  # noqa: E402
import tower_app.features.web.chat.mirror_md as mirror_md  # noqa: E402
import tower_app.features.web.chat.mirror_wdiff as wd  # noqa: E402


class Words(unittest.TestCase):
    def test_marks_only_changed_chars(self):
        a, b = wd.marks("货物行正下方的附注格（常落在第三栏）", "货物行正下方的附注格（常落在第四栏）")
        self.assertEqual((a, b), ([[15, 16]], [[15, 16]]))

    def test_unlike_lines_not_marked(self):
        self.assertEqual(wd.marks("abcdefgh", "12345678"), ([], []))

    def test_pair_blocks_by_index(self):
        r = wd.pair([("-", "foo = 1"), ("-", "bar = 2"), ("+", "foo = 9"), ("+", "bar = 8"), (" ", "x")])
        self.assertEqual(r, [[[6, 7]], [[6, 7]], [[6, 7]], [[6, 7]], []])

    def test_mark_html_escapes_and_shift(self):
        self.assertEqual(wd.mark_html("<b>x</b>", [[3, 4]]), "&lt;b&gt;<em>x</em>&lt;/b&gt;")
        self.assertEqual(wd.mark_html("bc", [[3, 4]], 2), "b<em>c</em>")

    def test_build_adds_ranges(self):
        d = md.build("a.py", [{"os": 1, "ns": 1, "lines": [["-", "x = 1"], ["+", "x = 2"]]}])
        self.assertEqual(d["hunks"][0]["lines"][0], ["-", "x = 1", [[4, 5]]])


class Fence(unittest.TestCase):
    def test_diff_lang_renders_rows(self):
        h = mirror_md.render("```diff\n- 旧的内容A\n+ 新的内容B\n 不变\n```")
        self.assertIn('<pre class="df">', h)
        self.assertIn('class="r m" data-s="-"', h)
        self.assertIn('class="r p" data-s="+"', h)
        self.assertEqual(h.count("<em>"), 4)
        self.assertNotIn("<code>", h)

    def test_untagged_all_diff_lines(self):
        self.assertIn('class="df"', mirror_md.render("```\n-a\n+b\n```"))

    def test_untagged_plain_list_stays_code(self):
        h = mirror_md.render("```\n- a\n- b\n```")
        self.assertIn("<pre><code>", h)

    def test_awaiting_card(self):
        h = mirror_md.render("做完了。\n\nAWAITING: 用户批不批 <方案>\n")
        self.assertIn('<div class="aw"><b>在等你</b><span>用户批不批 &lt;方案&gt;</span></div>', h)
        self.assertNotIn("AWAITING", h)
        self.assertNotIn('class="aw"', mirror_md.render("AWAITING: 无"))
        self.assertIn("<p>前一句</p>", mirror_md.render("前一句\nAWAITING: x"))

    def test_escape_and_hunk_header(self):
        h = mirror_md.render("```diff\n@@ -1 +1 @@\n-<script>\n+<b>\n```")
        self.assertNotIn("<script>", h)
        self.assertIn('class="r h"', h)
