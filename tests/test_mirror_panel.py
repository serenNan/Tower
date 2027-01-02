"""会话顶栏：Finder 文件夹与资料回形针入口保持原有操作语义。"""
import html
import json
import re
import sys
import unittest
from tests.feature_file import needs
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_panel as panel


class TestDocItems(unittest.TestCase):
    def test_only_reader_fields(self):
        """会话页左侧阅读区要的讲解页清单：只带 key/url/title/old/unread/mt，其余字段（rel、col…）不进 feed。"""
        ds = [{"key": "tower/#7 方案.md", "url": "/f/tower/%237%20%E6%96%B9%E6%A1%88.md", "title": "方案", "old": False, "unread": True, "mt": 1, "rel": "x", "col": "tower"}]
        import tower_plugins.docs.panel_part as panel_part
        self.assertEqual(panel_part.doc_items(ds), [{"key": "tower/#7 方案.md", "url": "/f/tower/%237%20%E6%96%B9%E6%A1%88.md", "title": "方案", "old": False, "unread": True, "mt": 1}])
        self.assertEqual(panel_part.doc_items([]), [])

    def test_bubble_doclink_merged_into_panel_docs(self):
        """agy/opencode/pi 或非 #编号 命名的讲解页，只要在气泡里渲染出 doclink，就会补录进左上角清单。"""
        import os, tempfile
        from unittest import mock
        import tower_plugins.docs.mirror_doclink as doclink
        with tempfile.TemporaryDirectory() as td:
            ho = Path(td) / ".local" / "handoff"
            ho.mkdir(parents=True)
            p = ho / "自由命名方案.md"
            p.write_text("<!-- 讲解页 -->\n# 自由命名方案\n", encoding="utf-8")
            env = {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(ho)}),
                   "TOWER_DOCS_SEEN": str(Path(td) / "seen.json"),
                   "TOWER_TASKS_FILE": str(Path(td) / "tasks.json")}
            with mock.patch.dict(os.environ, env):
                bubble_html = doclink.cards(f"<p>{p}</p>", "/s/w1:p9")
                _, dot, has, _, docs = panel.render({"id": "w1:p9", "name": "#Z 测试", "cwd": td}, None, bubbles=[("b1", bubble_html)])
                self.assertTrue(has)
                self.assertTrue(dot)
                self.assertEqual([d["key"] for d in docs], ["tower/自由命名方案.md"])


class TestButtons(unittest.TestCase):
    def test_doc_button_is_icon_only_with_hover_text(self):
        out = panel.buttons("w1:p7", False, True, None)
        a = re.search(r'<a[^>]*id="docbtn".*?</a>', out).group()
        self.assertIn('class="pill ico"', a)
        self.assertIn('title="方案 · 讲解页"', a)
        self.assertIn('aria-label="方案 · 讲解页"', a)
        self.assertNotIn('class="tx"', a)
        self.assertNotRegex(re.sub(r'<[^>]+>', '', a), '方案')

    def test_doc_folder_is_open_with_split_button_keeping_reveal_payload(self):
        body = json.dumps({"reveal": "tower/#7 方案.html"}, ensure_ascii=False)
        out = panel.buttons("w1:p7", True, True, body)
        box = re.search(r'<div[^>]*id="docdir".*?</div>', out, re.S).group()
        self.assertIn('data-body="' + html.escape(body) + '"', box)
        self.assertIn('ow-main', box)
        self.assertNotIn("M15 3h6v6", box)
        self.assertRegex(panel.buttons("w1:p7", False, False, body), r'id="docdir"[^>]*hidden')
        self.assertNotIn('id="docdir"', panel.buttons("w1:p7", False, True))

    def test_materials_uses_paperclip_and_keeps_button_and_unread_dot(self):
        out = panel.buttons("w1:p7", True, True)
        button = re.search(r'<button[^>]*id="matbtn".*?</button>', out).group()
        self.assertIn('aria-label="资料" title="资料"', button)
        self.assertIn('class="pill ico"', button)
        svg = ET.fromstring(re.search(r'<svg.*?</svg>', button).group())
        self.assertEqual(svg.attrib, {"viewBox": "0 0 24 24", "aria-hidden": "true"})
        self.assertIn("a6 6", svg.find("path").get("d"))
        self.assertIn("a4 4", svg.find("path").get("d"))
        self.assertIn("a2 2", svg.find("path").get("d"))
        self.assertIn('id="matdot"></i>', button)

    def test_core_panel_keeps_materials_and_artifacts_when_docs_off(self):
        from unittest import mock
        from tower_app.features.web.core import mirror_plugins
        with mock.patch.object(mirror_plugins, "ask", side_effect=lambda hook, *a, default=None, **kw: default):
            btns = panel.buttons("w1:p7", False, False)
            self.assertIn('id="matbtn"', btns)
            self.assertIn('id="artbtn"', btns)
            self.assertNotIn('id="docbtn"', btns)
            html_out, dot, has, body, items = panel.render(
                {"id": "w1:p7", "name": "测试"},
                {"repo": "/tmp/demo/.claude/worktrees/feat-a"},
            )
            self.assertNotIn("这条线的讲解页", html_out)
            self.assertIn("工作目录", html_out)
            self.assertEqual((dot, has, body, items), (False, False, "", []))

    @needs('company')
    def test_company_and_open_fallback_to_file_view_when_docs_off(self):
        from unittest import mock
        from tower_app.features.web.core import mirror_docs, mirror_plugins
        from tower_plugins.company import mirror_company_ui as co_ui
        from tower_app.features.sessions.launch import mirror_open
        with mock.patch.object(mirror_plugins, "ask", side_effect=lambda hook, *a, default=None, **kw: default):
            chunk = co_ui._local({"dockey": "companies/a.html", "featkey": "companies/b.md", "folder": False, "name": "示例"})
            self.assertNotIn("/docs/r", chunk)
            self.assertIn("/f/companies/a.html?embed=1", chunk)  # 电脑上在右侧格子里打开，不带会被拦下
            self.assertIn("/f/companies/b.md", chunk)
            with mock.patch.object(mirror_open, "in_docs", return_value=True), \
                    mock.patch.object(mirror_docs, "to_url", return_value="/f/tower/a.html"), \
                    mock.patch.object(mirror_open, "_spawn", return_value=(202, "ok")) as sp:
                mirror_open._launch("/tmp/a.html", "reader", None)
            self.assertIn("/f/tower/a.html", sp.call_args.args[0][-1])
            self.assertNotEqual(sp.call_args.args[0][0], mirror_open.OPEN_IN_BOARD)
