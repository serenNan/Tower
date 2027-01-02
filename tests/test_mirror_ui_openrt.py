"""「打开方式」前端：运行时脚本语法与契约、接线（会话页 / 浏览器桥 / 气泡里的文件卡片）、设置页第四页。浏览器行为靠预览截图验证。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.sessions.launch import mirror_ui_openrt as rt
from tower_app.features.sessions.launch import mirror_ui_openset as st
from tower_app.features.web.chat import mirror_sessions_ui as ui
from tower_plugins.browser import mirror_ui_browser as br
from tower_app.features.web.core import mirror_settings as settings


def node_check(test, js):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "x.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        test.assertEqual(r.returncode, 0, r.stderr)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestSyntax(unittest.TestCase):
    def test_runtime(self):
        node_check(self, rt.JS)

    def test_settings(self):
        node_check(self, st.JS.replace("<script>", "").replace("</script>", ""))

    def test_browser_bridge(self):
        node_check(self, br.JS)


class TestRuntimeContract(unittest.TestCase):
    def test_uses_single_config_endpoint_and_open(self):
        self.assertIn('"/open-config"', rt.JS)
        self.assertIn('"/open"', rt.JS)
        self.assertIn("X-Board-Token", rt.JS)

    def test_context_menu_items(self):
        self.assertIn("用内部浏览器打开", rt.JS)
        self.assertIn("用外部浏览器打开", rt.JS)
        self.assertIn('text:"复制链接"', rt.JS)
        self.assertIn("tbctx", rt.JS)  # 沿用顶栏右键菜单样式
        self.assertIn("contextmenu", rt.JS)

    def test_card_actions(self):
        self.assertIn(".fc-rev", rt.JS)
        self.assertIn("data-path", rt.JS.replace("dataset.path", "data-path"))
        self.assertIn('"finder"', rt.JS)

    def test_wired(self):
        self.assertIn("window.tnOpen", ui.JS)
        self.assertLess(ui.JS.index("window.tnOpen=") if "window.tnOpen=" in ui.JS else 0, ui.JS.index("__tnOw"))  # 运行时先于顶栏钮
        self.assertIn(".fcard", ui.CSS)
        self.assertIn("owctx", ui.CSS)
        self.assertIn("tnBrowserOpen", br.JS)
        self.assertIn("rule('url')", br.JS)  # 外部浏览器配置时不再由原拦截抢走


class TestBubbleWiring(unittest.TestCase):
    def test_ai_bubble_gets_cards(self):
        import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles
        src = Path(mirror_bubbles.__file__).read_text(encoding="utf-8")
        self.assertIn("mirror_filecard.cards(rendered)", src)


class TestSettingsPage(unittest.TestCase):
    def test_fourth_category(self):
        self.assertEqual([c for c, _ in settings.CATS], ["look", "notify", "app", "voice", "nav", "focus", "open", "ai", "small_model", "keys", "plugins"])
        self.assertIn(("open", "打开方式"), settings.CATS)
        self.assertIn('data-cat="open"', settings.PANEL)
        self.assertIn('id="owSet"', settings.PANEL)

    def test_page_script_reads_and_writes_same_config(self):
        self.assertIn('"/open-config"', st.JS)
        self.assertIn("POST", st.JS)
        self.assertIn("恢复默认", st.PANEL)
        self.assertIn("添加规则", st.PANEL)
        self.assertIn(st.JS, settings.JS)

    def test_how_labels_come_from_server_enum(self):
        from tower_app.features.sessions.launch import mirror_open_with as ow
        labels = [n for _, n in ow.HOWS]
        self.assertEqual(labels, ["看板阅读器", "内部浏览器", "外部浏览器", "指定 App", "Finder 中显示", "系统默认"])
        self.assertIn("D.hows.forEach", st.JS)  # 选项取自 /open-config，页面不另写一份


if __name__ == "__main__":
    unittest.main()
