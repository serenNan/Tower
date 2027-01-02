"""讲解页 md：标记识别、标题、渲染与目录扫描只收带标记的 md。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.stage_bar as stage_bar
import tower_app.features.web.core.mirror_docs as docs
import tower_plugins.docs.mirror_docs_view as docs_view
import tower_app.features.web.core.mirror_mdpage as mdpage
import tower_plugins.docs.mirror_live as live
import tower_app.features.sessions.launch.mirror_open as mirror_open


class TestMarkdownPage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / ".local" / "handoff"
        self.root.mkdir(parents=True)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.root)})}))
        self.page = self.root / "#F 讲解页换 md · 方案.md"
        self.page.write_text("<!-- 讲解页 -->\n# #F 讲解页换 md · 方案\n\n结论一句话。\n\n| 改前 | 改后 |\n|-|-|\n| a | b |\n", encoding="utf-8")
        self.brief = self.root / "#F 讲解页换 md.md"
        self.brief.write_text("## TL;DR\n交接书\n", encoding="utf-8")

    def test_is_page_needs_marker(self):
        self.assertTrue(stage_bar.is_page(str(self.page)))
        self.assertFalse(stage_bar.is_page(str(self.brief)))
        self.assertTrue(stage_bar.is_page("/x/a.html"))
        self.assertFalse(stage_bar.is_page(str(self.root / "missing.md")))

    def test_marker_must_be_first_line(self):
        self.brief.write_text("## TL;DR\n首行写 `<!-- 讲解页 -->` 才算\n", encoding="utf-8")
        self.assertFalse(stage_bar.is_page(str(self.brief)))

    def test_marker_change_invalidates_cache(self):
        self.assertFalse(stage_bar.is_page(str(self.brief)))
        self.brief.write_text("<!-- 讲解页 -->\n# 改成讲解页了\n", encoding="utf-8")
        self.assertTrue(stage_bar.is_page(str(self.brief)))

    def test_title_and_desc(self):
        self.assertEqual(stage_bar.md_title(self.page.read_text(encoding="utf-8")), "#F 讲解页换 md · 方案")
        self.assertEqual(docs_view.desc("tower", self.page.name), "结论一句话。")

    def test_render_shell_table_and_folding(self):
        out = mdpage.render(self.page.read_bytes() + b"\n<details><summary>more</summary>\n\n## x\n\n</details>\n").decode()
        self.assertTrue(out.startswith("<!doctype html>"))
        self.assertIn("<title>#F 讲解页换 md · 方案</title>", out)
        self.assertIn("<th>改前</th>", out)
        self.assertIn("<details><summary>more</summary>", out)
        self.assertIn("color-scheme:light dark", out)
        self.assertIn("mirror-appearance", out)  # 跟随看板外观设置

    def test_headings_follow_palette_tokens(self):
        out = mdpage.render("# A\n## B\n### C\n".encode()).decode()
        self.assertIn('<h2 id="b">B</h2>', out)  # 只补 id（页内锚点用），不按内容加类
        self.assertIn("mirror-themes", out)  # 跟随看板主题设置
        for rule in ("h1{color:var(--acc)", "h2{color:var(--done)", "h3{color:var(--wait)"):
            self.assertIn(rule, out)

    def test_render_falls_back_to_pre_without_library(self):
        with mock.patch.object(mdpage, "_MD", None):
            out = mdpage.render(b"# T\n<b>x</b>").decode()
        self.assertIn("<pre># T\n&lt;b&gt;x&lt;/b&gt;</pre>", out)

    def test_latest_url_counts_marked_md_not_brief(self):
        old = self.root / "#F 讲解页换 md · 旧方案.html"
        old.write_text("<title>旧</title>", encoding="utf-8")
        os.utime(old, (1, 1))
        os.utime(self.page, (2, 2))
        os.utime(self.brief, (3, 3))  # 交接书更新，但不算讲解页
        self.assertEqual(live.latest_url("tower", str(old)), docs.to_url(str(self.page)))

    def test_open_doc_accepts_md_with_or_without_mark(self):
        with mock.patch.object(mirror_open, "_spawn", return_value=(202, "ok")) as spawn:
            self.assertEqual(mirror_open._doc("tower/" + self.page.name), (202, "ok"))
            self.assertEqual(mirror_open._doc("tower/" + self.brief.name), (202, "ok"))  # 阅读页能看没标记的 .md，「在 Mac 上打开」也得能开
        self.assertEqual(spawn.call_count, 2)

    def test_scan_lists_marked_md_only(self):
        names = {os.path.basename(rel) for rel, _ in docs._scan(self.root, False)}
        self.assertIn(self.page.name, names)
        self.assertNotIn(self.brief.name, names)


if __name__ == "__main__":
    unittest.main()
