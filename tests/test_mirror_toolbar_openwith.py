"""「用 App 打开」分体钮走完整的顶栏图标定制：拖动换位、顺序持久化、隐藏/放回；主钮和 ∨ 在同一个外壳里整体移动。
拖动/隐藏/放回的真浏览器行为见预览截图（/private/tmp/tower-openwith-shots/drag-*.png、hide-menu-*.png）；这里守住接线。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.chat import mirror_ui_toolbar as tb
import tower_app.features.web.chat.mirror_panel as panel


class TestToolbarIntegration(unittest.TestCase):
    def test_in_customization_table_and_visible_by_default(self):
        self.assertIn('["docdir","#docdir","打开方式"]', tb.JS)
        self.assertNotIn('"docdir"]', re.search(r"DH=\[[^\]]*\]", tb.JS).group())  # 默认显示，不在默认隐藏里

    def test_split_button_is_one_direct_child_of_acts(self):
        out = panel.buttons("w1:p7", False, True, '{"reveal":"tower/a.html"}')
        wrap = re.search(r'<div class="ow" id="docdir".*?</div></div>', out, re.S).group()
        self.assertEqual(wrap.count("ow-main"), 1)
        self.assertEqual(wrap.count("ow-more"), 1)  # 两半都在同一个外壳里，工具栏只认外壳（.acts 的直接子元素）为一个图标
        self.assertNotIn("data-tbk", wrap)  # data-tbk 由脚本只挂在外壳上

    def test_hidden_menu_entry_handles_img_icon_and_skips_docless_session(self):
        self.assertIn('querySelector("svg,img")', tb.JS)
        self.assertIn("!e.hidden", tb.JS)  # 没讲解页（外壳带 hidden）时不进「···」菜单

    def test_drag_swallows_follow_up_click(self):
        # 拖完松手补的 click 在 window 捕获阶段被吞，主钮 / ∨ 各自挂在 document 的点击处理拿不到，所以不会误开下拉或误发 /open
        self.assertIn('window.addEventListener("click",function(e){if(sup)', tb.JS)
        self.assertIn("stopImmediatePropagation", tb.JS)


if __name__ == "__main__":
    unittest.main()
