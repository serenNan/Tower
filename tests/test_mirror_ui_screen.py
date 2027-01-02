"""会话页不再展示「CLI 当前画面」折叠区：整页 CSS/JS、渲染出的片段、模块本身都不该再出现这块。

后端只读接口 GET /s/<pane>/screen 和终端打开能力保留，这里只钉住前端展示已移除。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
from tests.test_mirror_park_button import chat  # noqa: E402


class TestCliScreenRemoved(unittest.TestCase):
    def test_page_js_and_css_have_no_cli_screen_block(self):
        page = ui.JS + ui.CSS
        self.assertNotIn("CLI 当前画面", page)   # 折叠区的标题字
        self.assertNotIn("cli-screen", page)     # 它的容器样式/选择器
        self.assertNotIn("/screen'", page)       # 不再轮询只读屏幕接口
        self.assertNotIn("当前画面", page)

    def test_session_fragment_has_no_disclosure(self):
        h = chat()
        self.assertNotIn("CLI 当前画面", h)
        self.assertNotIn("cli-screen", h)

    def test_screen_module_is_gone(self):
        with self.assertRaises(ImportError):
            __import__("mirror_ui_screen")


if __name__ == "__main__":
    unittest.main()
