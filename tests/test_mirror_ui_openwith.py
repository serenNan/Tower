"""会话页顶栏「用 App 打开」分体按钮：渲染、脚本语法、接线、顶栏可隐藏（真浏览器行为靠预览截图验证）。"""
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.chat import mirror_sessions_ui as ui, mirror_ui_toolbar as tb
from tower_app.features.sessions.launch import mirror_ui_openwith as ow
import tower_app.features.web.chat.mirror_panel as panel

BODY = json.dumps({"reveal": "tower/#7 方案.md"}, ensure_ascii=False)


class TestMarkup(unittest.TestCase):
    def test_split_button_structure(self):
        out = ow.button(BODY)
        self.assertIn('id="docdir"', out)
        self.assertIn('data-body="' + html.escape(BODY) + '"', out)
        self.assertIn('ow-main', out)
        self.assertIn('ow-more', out)
        self.assertIn('aria-haspopup="menu"', out)
        self.assertNotIn('<img', out)  # 图标由脚本按「打开方式」配置填（真 App 图标 / 阅读器 / 浏览器），服务端不猜
        self.assertNotIn("M15 3h6v6", out)

    def test_hidden_when_no_docs(self):
        self.assertRegex(ow.button(BODY, hidden=True), r'id="docdir"[^>]*hidden')
        self.assertNotRegex(ow.button(BODY), r'id="docdir"[^>]*hidden')

    def test_panel_uses_it(self):
        out = panel.buttons("w1:p7", True, True, BODY)
        self.assertIn('class="ow"', out)
        self.assertNotIn('macbtn" id="docdir"', out)
        self.assertRegex(panel.buttons("w1:p7", False, False, BODY), r'id="docdir"[^>]*hidden')
        self.assertNotIn('id="docdir"', panel.buttons("w1:p7", False, True))  # 只读页不出遥控按钮


class TestRuntime(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "ow.js"
            f.write_text(ow.JS, encoding="utf-8")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_js_contract(self):
        self.assertIn("window.tnOpen", ow.JS)  # 配置与打开动作都在 mirror_ui_openrt，这里不另写一套
        self.assertNotIn("fetch(", ow.JS)
        self.assertIn("tower-openwith", ow.JS)  # 默认 App 偏好 key
        for m in re.finditer(r"localStorage\.(get|set)Item", ow.JS):  # 读写都包在 try 里
            self.assertIn("try{", ow.JS[max(0, m.start() - 120):m.start()])

    def test_wired_into_session_page(self):
        self.assertIn("tower-openwith", ui.JS)
        self.assertIn(".ow-main", ui.CSS)

    def test_toolbar_can_hide_it(self):
        self.assertIn('["docdir","#docdir","打开方式"]', tb.JS)
        self.assertNotIn('DH=["lite","rm","park","pin","bark","docdir"', tb.JS)  # 默认显示
        self.assertIn('querySelector("svg,img")', tb.JS)  # 隐藏后菜单里的图标兼容 img
