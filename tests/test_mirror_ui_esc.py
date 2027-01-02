"""Esc 撤回前端（mirror_ui_esc）：JS 逻辑靠浏览器实测，这里锁住钩子和接入点。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS  # noqa: E402
from tower_app.features.web.chat.mirror_ui_input import INP_JS  # noqa: E402


class TestEscJs(unittest.TestCase):
    def test_wired_after_input_layer(self):
        self.assertIn(ESC_JS, ui.JS)
        self.assertLess(ui.JS.index(INP_JS), ui.JS.index(ESC_JS))  # 先关 / 面板和确认框，再轮到撤回

    def test_hooks(self):
        for s in ('"/undo"', "window.tnEsc=", "esc0(e)", "esLast", "document.activeElement!==t", "e.isComposing", "restored", "JSON.stringify({text:"):
            self.assertIn(s, ESC_JS, s)
        self.assertNotIn("blur", ESC_JS)  # 输入框里 Esc 不失焦（归终端语义）

    def test_esc_no_longer_undoes_recent_send(self):
        """用户定的交互：单 Esc 一律打断，不再改道去撤回；撤回只留气泡按钮。"""
        self.assertNotIn("esUndo();return true", ESC_JS)
        self.assertNotIn("Date.now()-esLast.at<300000", ESC_JS)
        self.assertIn("retry.onclick=function(){esUndo(s)}", ESC_JS)  # 显式入口还在

    def test_not_recorded_with_attachments(self):
        self.assertIn("if(it.length)return", ESC_JS)  # 带附件的消息终端里多一段文字，对不上，不记


if __name__ == "__main__":
    unittest.main()
