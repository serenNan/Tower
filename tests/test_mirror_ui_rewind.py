"""rewind 前端（mirror_ui_rewind）：JS 逻辑靠浏览器实测，这里锁住钩子、接入顺序和 Restore code 不开放。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS  # noqa: E402
from tower_app.features.web.chat.mirror_ui_rewind import REW_CSS, REW_JS  # noqa: E402


class TestRewindJs(unittest.TestCase):
    def test_wired_after_esc_layer(self):
        self.assertIn(REW_JS, ui.JS)
        self.assertLess(ui.JS.index(ESC_JS), ui.JS.index(REW_JS))
        self.assertIn(".rwmask{", ui.CSS)
        self.assertIn(".rwmask{", REW_CSS)
        self.assertNotIn("__COL__", ui.CSS)

    def test_hooks(self):
        for s in ('"/rewind"', 'op:"open"', 'op:"pick"', 'op:"act"', 'op:"cancel"', "now-st.at<=RW_DBL", "window.tnEsc=", "rw0(e)", "esBusy", "textContent"):
            self.assertIn(s, REW_JS, s)
        self.assertNotIn("innerHTML=m", REW_JS)  # 终端屏幕文字只走 textContent

    def test_no_undo_takeover_and_stop_is_awaited(self):
        """单 Esc 不再让给 undo 层；stop 保存成 inflight，成功且就绪才 open。"""
        self.assertNotIn("undoOwns", REW_JS)
        self.assertNotIn("delegate", REW_JS)
        self.assertIn("rwStopP=", REW_JS)
        self.assertIn("rwAfterStop()", REW_JS)
        self.assertIn("rwGen", REW_JS)  # mount / 关闭 / 切 pane 递增代次，旧响应不落新页
        self.assertIn("rwBusy", REW_JS)  # pick/act 在途禁止再次提交

    def test_code_actions_greyed(self):
        self.assertIn("o.ok", REW_JS)
        self.assertIn("请到 Mac 上操作", REW_JS)


if __name__ == "__main__":
    unittest.main()
