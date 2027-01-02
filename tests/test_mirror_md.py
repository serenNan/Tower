import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import tower_app.features.web.chat.mirror_md as md  # noqa: E402


class RenderTest(unittest.TestCase):
    def test_masked_stars_not_bold(self):
        h = md.render("token=*** 和 密码：*** 之间")
        self.assertNotIn("<strong>", h)
        self.assertIn("<strong>粗</strong>", md.render("**粗**"))

    def test_h4_heading(self):
        h = md.render("#### 小节\n正文")
        self.assertIn("<h6>小节</h6>", h)
        self.assertNotIn("####", h)

    def test_code_block_verbatim(self):
        h = md.render("```py\nx = **a** <b>\n```")
        self.assertIn("<pre><code>x = **a** &lt;b&gt;</code></pre>", h)
        self.assertNotIn("<strong>", h)

    def test_headings(self):
        h = md.render("# A\n## B\n### C")
        for t in ("<h4>A</h4>", "<h5>B</h5>", "<h6>C</h6>"):
            self.assertIn(t, h)

    def test_lists(self):
        h = md.render("- a\n  - b\n* c")
        self.assertEqual(h, "<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>")
        self.assertEqual(md.render("1. x\n2. y"), "<ol><li>x</li><li>y</li></ol>")
        self.assertIn('<ol start="2"><li>y</li></ol>', md.render("1. x\n改法\n2. y"))  # 隔了段落编号接着排

    def test_table(self):
        h = md.render("|a|b|\n|---|:-:|\n|1|**2**|")
        self.assertIn("<thead><tr><th>a</th><th>b</th></tr></thead>", h)
        self.assertIn("<td>1</td><td><strong>2</strong></td>", h)

    def test_bad_table_is_paragraph(self):
        h = md.render("|a|b|\n|1|2|")
        self.assertNotIn("<table", h)
        self.assertEqual(h, "<p>|a|b|<br>|1|2|</p>")

    def test_inline(self):
        h = md.render("`c **x**` 与 **粗** 与 [站](https://a.com/?q=1&r=2)")
        self.assertIn("<code>c **x**</code>", h)
        self.assertIn("<strong>粗</strong>", h)
        self.assertIn('<a href="https://a.com/?q=1&amp;r=2" target="_blank" rel="noopener noreferrer">站</a>', h)

    def test_paragraphs(self):
        self.assertEqual(md.render("a\nb\n\nc"), "<p>a<br>b</p><p>c</p>")

    def test_xss(self):
        h = md.render("<script>alert(1)</script>\n[x](javascript:alert(1))\n**<img src=x onerror=1>**\n```\n<b>\n```")
        for bad in ("<script", "<img", 'href="javascript:', "<a ", "<strong onerror"):
            self.assertNotIn(bad, h)
        self.assertNotIn("<b>", h)
        self.assertIn("[x](javascript:alert(1))", h)
        self.assertIn("&lt;b&gt;", h)

    def test_quote_cannot_break_href(self):
        h = md.render('[x](https://a.com/"onmouseover="1)')
        self.assertNotIn('"onmouseover', h)

    def test_blockquote_merges_lines(self):
        h = md.render("> HLC（东胜）：这票\n> A. 自动补\n>B. 手动补 **粗** `码`\n\n后文")
        self.assertEqual(h.count("<blockquote>"), 1)
        self.assertNotIn("&gt;", h)
        self.assertIn("A. 自动补<br>B. 手动补 <strong>粗</strong> <code>码</code>", h)
        self.assertIn("<p>后文</p>", h)

    def test_blockquote_nested_and_escape(self):
        h = md.render("> 外\n>> 内 <b>")
        self.assertEqual(h.count("<blockquote>"), 2)
        self.assertIn("&lt;b&gt;", h)

    def test_hr_and_strike(self):
        self.assertIn("<hr>", md.render("上\n\n---\n\n下"))
        self.assertIn("<del>旧</del>", md.render("~~旧~~新"))

    def test_table_and_nested_list_still_ok(self):
        self.assertIn("<table>", md.render("|a|b|\n|-|-|\n|1|2|"))
        self.assertIn("<ul><li>a<ul><li>b</li></ul></li></ul>", md.render("- a\n  - b"))

HS = "按你给的格式重写了：\n1. 电放怎么录\n资料写电放时 <b>录</b> 吗？\n\n2. 联络人\n填的是 **ERIC** / `86-0532`，每票都填？"


class LinkTest(unittest.TestCase):
    def link(self, url, label=None):
        import html
        return (f'<a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">'
                f'{html.escape(label or url)}</a>')

    def test_bare_urls_hosts_ports_paths_and_queries(self):
        for url in ("http://localhost", "http://127.0.0.1:8097", "http://192.168.1.2:8080/a?q=1&b=2",
                    "https://example.com/路径?q=中文#片段", "http://[::1]:8097/a"):
            with self.subTest(url=url):
                self.assertEqual(md.render("地址：" + url), "<p>地址：" + self.link(url) + "</p>")

    def test_punctuation_is_outside_link(self):
        for mark in ("。", "，", "；", "：", "！", "？", "、", "）", "】", "》", "”", "’", ".", ",", ")", ").", "])."):
            with self.subTest(mark=mark):
                self.assertEqual(md.render("http://127.0.0.1:8097" + mark),
                                 "<p>" + self.link("http://127.0.0.1:8097") + mark + "</p>")

    def test_inline_and_fenced_code_stay_literal(self):
        code = "http://localhost:8097 [站](https://example.com) [报告](/tmp/a.html)"
        self.assertEqual(md.render("`" + code + "`"), "<p><code>" + code + "</code></p>")
        self.assertEqual(md.render("```text\n" + code + "\n```"), "<pre><code>" + code + "</code></pre>")

    def test_markdown_links_do_not_nest_anchors(self):
        h = md.render("[https://example.com](http://localhost:8097/a?q=1&b=2) **http://localhost**")
        self.assertEqual(h, "<p>" + self.link("http://localhost:8097/a?q=1&b=2", "https://example.com")
                         + " <strong>" + self.link("http://localhost") + "</strong></p>")

    def test_local_markdown_paths_only_show_label(self):
        for path in ("/tmp/排查报告.html", "./报告.html", "../报告.html", "~/报告.html", "C:\\报告.html",
                     "</tmp/a.html>", "</tmp/报告 空格.html>", "file:///tmp/a.py", "file:///tmp/a.py#L10-L20"):
            with self.subTest(path=path):
                self.assertEqual(md.render("[**排查报告**](" + path + ")"), "<p><strong>排查报告</strong></p>")

    def test_file_uri_handoff_decodes_to_code_path_and_blocks_xss(self):
        h = md.render("[方案](file:///Users/me/Tower/.local/handoff/%23A%20%E6%96%B9%E6%A1%88.md)")
        self.assertEqual(h, "<p><code>/Users/me/Tower/.local/handoff/#A 方案.md</code></p>")
        bad = md.render("[x](file:///Users/me/.local/handoff/%3Cimg%3E.md)")
        self.assertNotIn("<img", bad)
        self.assertNotIn("<a ", bad)
        self.assertEqual(md.render("[x](file://evil.test/a.md)"), "<p>[x](file://evil.test/a.md)</p>")

    def test_multiple_links_and_uppercase_scheme(self):
        self.assertEqual(md.render("HTTP://localhost:8097, https://example.com."),
                         "<p>" + self.link("HTTP://localhost:8097") + ", " + self.link("https://example.com") + ".</p>")

    def test_unsafe_schemes_stay_literal(self):
        for text in ("javascript:alert(1)", "[点](javascript:alert(1))", "[点](data:text/html,x)", "[点](//evil.test)"):
            with self.subTest(text=text):
                self.assertNotIn("<a ", md.render(text))
        self.assertEqual(md.render("[点](javascript:alert(1))"), "<p>[点](javascript:alert(1))</p>")

    def test_html_and_attribute_injection_stay_escaped(self):
        h = md.render('http://localhost/?q=1&x=2\" onmouseover=\"alert(1) <img src=x onerror=alert(1)>')
        self.assertIn(self.link("http://localhost/?q=1&x=2"), h)
        self.assertNotIn('<img', h)
        self.assertNotIn('" onmouseover=', h)
        self.assertIn("&lt;img", h)


class HuashuTest(unittest.TestCase):
    def test_card_and_sections(self):
        h = md.render("```话术\n" + HS + "\n```")
        self.assertIn('<div class="hs"', h)
        self.assertNotIn("<pre", h)
        self.assertEqual(h.count('class="hsb"'), 2)  # 两节各一个
        self.assertEqual(h.count("hs-all"), 1)

    def test_plain_fence_untouched(self):
        h = md.render("```\n1. a\n```")
        self.assertIn("<pre><code>1. a</code></pre>", h)
        self.assertNotIn("hs", h)

    def test_raw_strips_marks_and_escapes(self):
        h = md.render("```话术\n" + HS + "\n```")
        self.assertNotIn("**", h)
        self.assertNotIn("`", h)
        self.assertIn("填的是 ERIC / 86-0532，每票都填？", h)
        self.assertIn("&lt;b&gt;录&lt;/b&gt;", h)
        self.assertNotIn("<b>", h)
        self.assertIn('data-raw="1. 电放怎么录\n', h)  # 分节复制只含本节
        self.assertIn('data-raw="按你给的格式重写了：\n1. 电放怎么录', h)  # 整段含引导句


class ChatWaitingTest(unittest.TestCase):
    def test_chat_groups_preserve_original_numbers(self):
        raw = "AWAITING: 1. 等你拍方案 2. Codex 在做高亮 3. 你回确认"
        out = md.render(raw, chat=True)
        orange, blue = out.split('<div class="aw-others">')
        self.assertIn('>1. 等你拍方案</li>', orange)
        self.assertIn('>3. 你回确认</li>', orange)
        self.assertNotIn('2. Codex', orange)
        self.assertIn('<b>在等别人</b>', blue)
        self.assertIn('<li>2. Codex 在做高亮</li>', blue)
        default = md.render(raw)
        self.assertNotIn('aw-others', default)
        self.assertIn('<li>2. Codex 在做高亮</li>', default)

    def test_chat_single_item_retains_inline_markdown(self):
        out = md.render('AWAITING: 等客户 **回信** [资料](https://example.test)', chat=True)
        self.assertNotIn('class="aw"', out)
        self.assertIn('<strong>回信</strong>', out)
        self.assertIn('<a href="https://example.test"', out)
        self.assertIn('class="aw-others"', out)

    def test_chat_multiline_quote_and_code(self):
        out = md.render('> AWAITING: 1. 你回方案 2. 待我审\n\n```\nAWAITING: 等客户\n```', chat=True)
        self.assertIn('<blockquote><div class="aw">', out)
        self.assertIn('<b>在等别人</b>', out)
        self.assertIn('<pre><code>AWAITING: 等客户</code></pre>', out)


if __name__ == "__main__":
    unittest.main()
