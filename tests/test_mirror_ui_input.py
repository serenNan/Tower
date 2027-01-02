"""输入框前端（mirror_ui_input）：JS 逻辑靠浏览器实测，这里锁住钩子、危险指令清单和接入点，防被改丢。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_keys as mirror_keys  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_app.features.web.chat.mirror_slash as mirror_slash  # noqa: E402
from tower_app.features.web.chat.mirror_ui_input import INP_JS  # noqa: E402


class TestInputJs(unittest.TestCase):
    def test_wired_into_chat_page(self):
        self.assertIn(INP_JS, ui.JS)
        self.assertIn(".slp{", ui.CSS)
        self.assertNotIn("__COL__", ui.CSS)

    def test_danger_list_embedded_and_exact(self):
        self.assertIn("inD=" + json.dumps(list(mirror_slash.DANGER)), INP_JS)
        self.assertEqual(set(mirror_slash.DANGER), {"model", "clear", "exit", "quit", "reset", "new"})

    def test_hooks(self):
        for s in ('"/slash"', '"/hist"', "window.tnEsc=", 'charAt(0)==="!"', "f.dataset.ok", "inD.indexOf(", '"Tab"', '"ArrowUp"', "},true)"):
            self.assertIn(s, INP_JS, s)
        self.assertEqual(INP_JS.count("%%"), 0)  # 格式化后不能残留 %%
        self.assertIn("e.altKey", INP_JS)  # 带 ⌥ 的 ↑↓ 归「跳上一问」，不翻历史

    def test_esc_chain(self):
        self.assertIn("window.tnEsc&&window.tnEsc(e)", mirror_keys.JS)


if __name__ == "__main__":
    unittest.main()
