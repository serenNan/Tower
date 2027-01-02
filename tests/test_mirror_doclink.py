"""讲解页卡片：真实文件校验、HTML 边界与重复渲染。"""
import html
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.docs.mirror_doclink as doclink


class TestDoclink(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / ".local" / "handoff"
        self.root.mkdir(parents=True)
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.root)})}))
        self.path = self.root / "#A 看板 DS & 图标 · 方案.html"
        self.path.write_text("<title>方案</title>", encoding="utf-8")

    def test_code_path_with_spaces_and_escaping(self):
        text = f"<code>{html.escape(str(self.path))}</code>"
        out = doclink.cards(text, "/s/w1:p1")
        key = quote("tower/" + self.path.name, safe="")
        self.assertIn(f'/docs/r?doc={key}&from=%2Fs%2Fw1%3Ap1', out)
        self.assertIn('class="doclink"', out)
        self.assertIn("讲解页 · 方案", out)
        self.assertNotIn(".local/handoff", out)
        self.assertNotIn("<code>", out)

    def test_bare_path(self):
        out = doclink.cards(f"<p>讲解页 {html.escape(str(self.path))}，请看。</p>")
        self.assertIn('<p>讲解页 <a class="doclink"', out)
        self.assertTrue(out.endswith("</a>，请看。</p>"))

    def test_missing_file_unchanged(self):
        text = f"<code>{self.root / 'missing.html'}</code>"
        self.assertEqual(doclink.cards(text), text)

    def test_escape_unchanged(self):
        outside = self.root.parent / "outside.html"
        outside.write_text("outside", encoding="utf-8")
        text = f"<code>{self.root}/../outside.html</code>"
        self.assertEqual(doclink.cards(text), text)

    def test_marked_markdown_becomes_card(self):
        path = self.root / "#A 看板 · 方案.md"
        path.write_text("<!-- 讲解页 -->\n# #A 看板 · 方案\n", encoding="utf-8")
        out = doclink.cards(f"<code>{path}</code>")
        self.assertIn('class="doclink"', out)
        self.assertIn(quote("tower/" + path.name, safe=""), out)

    def test_file_uri_markdown_link_becomes_card(self):
        import tower_app.features.web.chat.mirror_md as md
        path = self.root / "#A 看板 · 方案.md"
        path.write_text("<!-- 讲解页 -->\n# #A 看板 · 方案\n", encoding="utf-8")
        rendered = md.render(f"[方案](file://{quote(str(path), safe='/')})")
        out = doclink.cards(rendered, "/s/w1:p1")
        self.assertIn('class="doclink"', out)
        self.assertIn(quote("tower/" + path.name, safe=""), out)
        self.assertNotIn("file://", out)

    def test_unmarked_markdown_unchanged(self):
        path = self.root / "note.md"
        path.write_text("note", encoding="utf-8")
        for text in (str(path), f"<code>{path}</code>"):
            with self.subTest(text=text):
                self.assertEqual(doclink.cards(text), text)

    def test_idempotent(self):
        for text in (str(self.path), f"<code>{html.escape(str(self.path))}</code>"):
            out = doclink.cards(text)
            self.assertEqual(doclink.cards(out), out)

    def test_attributes_and_existing_links_unchanged(self):
        path = html.escape(str(self.path))
        for text in (f'<a href="{path}">{path}</a>',
                     f'<span title="{path}">已有资料</span>',
                     f"<span title='{path}'>已有资料</span>"):
            with self.subTest(text=text):
                self.assertEqual(doclink.cards(text), text)

    def test_title_escaped(self):
        path = self.root / "说明 & 细节.html"
        path.write_text("page", encoding="utf-8")
        self.assertIn("讲解页 · 说明 &amp; 细节", doclink.cards(str(path)))

    def test_html_suffix_only(self):
        path = self.root / "page.html.bak"
        path.write_text("page", encoding="utf-8")
        self.assertEqual(doclink.cards(str(path)), str(path))

    def test_card_data_attrs_and_extract_keys(self):
        p2 = self.root / "#B 另一份.md"
        p2.write_text("<!-- 讲解页 -->\n# #B 另一份\n", encoding="utf-8")
        out = doclink.cards(f"<p>{html.escape(str(self.path))} 和 {p2} 再提一次 {html.escape(str(self.path))}</p>", "/s/w1:p1")
        self.assertIn('data-doc-key="tower/#A 看板 DS &amp; 图标 · 方案.html"', out)
        self.assertIn('data-doc-url="/f/tower/', out)
        self.assertIn('data-doc-title="方案"', out)
        self.assertEqual(doclink.extract_keys(out), ["tower/#A 看板 DS & 图标 · 方案.html", "tower/#B 另一份.md"])
        self.assertEqual(doclink.extract_keys("<p>无卡片</p>"), [])
