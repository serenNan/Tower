"""会话页终端风样式（mirror_ui_cc）：手机底部状态行、后台命令行、子任务列表的左右留位。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_cc as cc


class FooterIndentTest(unittest.TestCase):
    def rules(self):
        return re.findall(r"html\[data-tabs\] body ([^{]+)\{([^}]*)\}", cc.CSS)

    def test_footer_rows_share_left_edge_and_leave_room_on_the_right_for_perf_dot(self):
        """手机不再单独摆性能圆点：状态行左右与输入区对齐（不再右留 40px），无状态行时输入框底留 8px 安全区。"""
        rules = self.rules()
        stbar = ";".join(body for sel, body in rules if sel.strip() == ".stbar")
        self.assertIn("display:flex", stbar)
        self.assertIn("white-space:nowrap", stbar)
        self.assertIn("overflow:hidden", stbar)
        self.assertNotIn("padding-right:40px", cc.CSS)
        self.assertNotIn("tn-perf-below", cc.CSS)
        # 整份样式里这两行都不许再有左缩进
        css = re.sub(r"/\*.*?\*/", "", cc.CSS, flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if re.search(r"\.(bgf|sublist)(?![\w-])[^,]*$|\.(bgf|sublist)(?![\w-])\s*[,)]", sel.strip()):
                self.assertNotIn("padding-left", body, sel)


class KbAgentRowTest(unittest.TestCase):
    MOBILE = "@media(max-width:600px),(pointer:coarse) and (max-width:899px){"

    def block(self):
        m = re.search(re.escape(self.MOBILE) + r"((?:[^{}]*\{[^{}]*\})*)\}", cc.CSS, re.S)
        self.assertTrue(m, "缺手机断点的键盘 Agent 行规则")
        return m.group(1)

    def rules(self):
        return re.findall(r"([^{}]+)\{([^{}]*)\}", self.block())

    def test_kb_mobile_sublist_is_one_scrollable_row_without_safe_area_gap(self):
        rules = self.rules()
        row = [body for sel, body in rules if sel.strip() == "body.kb .sublist:not([hidden])"]
        self.assertEqual(len(row), 1)
        body = row[0]
        self.assertIn("display:flex", body)
        self.assertIn("flex-wrap:nowrap", body)
        self.assertIn("overflow-x:auto", body)
        self.assertIn("white-space:nowrap", body)
        self.assertNotIn("safe-area-inset-bottom", body)
        self.assertIn("margin-bottom:", body)

    def test_kb_mobile_keeps_each_agent_link_tappable_and_shrinkable_to_fit(self):
        css = self.block()
        self.assertRegex(css, r"body\.kb \.sublist a,body\.kb \.sublist \.sa\{[^}]*flex:none")
        self.assertRegex(css, r"body\.kb \.sublist \.sm[^{]*\{[^}]*display:none")

    def test_collapse_only_while_keyboard_open_in_mobile_media_query(self):
        for sel, body in self.rules():
            self.assertTrue(sel.strip().startswith("body.kb .sublist"), sel)
        self.assertNotIn("body.kb .sublist", cc.CSS.split(self.MOBILE)[0])
        base = re.search(r"(?<![/\w-])\.sublist\{([^}]*)\}", cc.CSS).group(1)
        self.assertNotIn("display:flex", base)


if __name__ == "__main__":
    unittest.main()
