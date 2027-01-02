"""diff 行的语法着色：按文件后缀分语言，只染 注释 / 字符串 / 数字 / 关键字 / 函数名，和词级变动标记 <em> 叠加。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_hl as hl  # noqa: E402
import tower_app.features.web.chat.mirror_tools_html as th  # noqa: E402
from tower_app.features.web.chat.mirror_wdiff import mark_html  # noqa: E402


class TestHighlight(unittest.TestCase):
    def test_python_tokens(self):
        h = hl.render('def foo(x): return "a"  # c', [], 0, "py")
        for want in ('<b class="hl-k">def</b>', '<b class="hl-f">foo</b>', '<b class="hl-k">return</b>', '<b class="hl-s">&quot;a&quot;</b>', '<b class="hl-c"># c</b>'):
            self.assertIn(want, h)

    def test_hash_inside_string_is_not_a_comment(self):
        h = hl.render('x = "#not"', [], 0, "py")
        self.assertIn('<b class="hl-s">&quot;#not&quot;</b>', h)
        self.assertNotIn('class="hl-c"', h)

    def test_word_marks_overlay_tokens(self):
        h = hl.render("x = 12", [[4, 6]], 0, "py")
        self.assertIn("<em>", h)
        self.assertIn('<b class="hl-n">12</b>', h)
        self.assertEqual(h.replace("<em>", "").replace("</em>", "").count('class="hl-n"'), 1)

    def test_shift_and_escape(self):
        h = hl.render('a < "b"', [[0, 1]], 2, "js")
        self.assertIn("&lt;", h)
        self.assertIn('<b class="hl-s">&quot;b&quot;</b>', h)

    def test_unknown_language_falls_back_to_plain_marks(self):
        self.assertEqual(hl.render("a <b>", [[0, 1]], 0, "xyz"), mark_html("a <b>", [[0, 1]], 0))
        self.assertEqual(hl.render("a <b>", [], 0, None), mark_html("a <b>", [], 0))

    def test_languages_by_extension(self):
        self.assertEqual(hl.lang_of("/r/mirror_ui_a.py"), "py")
        self.assertEqual(hl.lang_of("a/b/x.TSX"), "js")
        self.assertEqual(hl.lang_of("s.css"), "css")
        self.assertEqual(hl.lang_of("README"), None)

    def test_css_and_json(self):
        self.assertIn('class="hl-b">--faint', hl.render("color:var(--faint);", [], 0, "css"))
        self.assertIn('<b class="hl-f">&quot;name&quot;</b>', hl.render('  "name": "x",', [], 0, "json"))

    def test_mini_diff_is_colored_by_file_extension(self):
        d = dict(file="/r/a.py", add=1, **{"del": 0}, isNew=False, hunks=[dict(os=1, ns=1, lines=[["+", "return 1"]])])
        h = th.mini(dict(id="a", kind="edit", status="ok", arg="/r/a.py", diff=d))
        self.assertIn('<b class="hl-k">return</b>', h)
        d["file"] = "/r/notes.xyz"
        self.assertNotIn('class="hl-k"', th.mini(dict(id="a", kind="edit", status="ok", arg="x", diff=d)))


if __name__ == "__main__":
    unittest.main()
