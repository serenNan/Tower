"""机器人资料卡（页内右滑抽屉）的静态结构、语法与入口接线测试。"""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_plugins.bots import profile_ui, side_ui, sidebar


class BotsProfileUiTests(unittest.TestCase):
    def test_profile_drawer_bundled_into_chat_assets(self):
        css = sidebar.chat_css()
        js = sidebar.chat_js()
        self.assertIn(".bt-cv", css)
        self.assertIn(".bt-cd", css)
        self.assertIn("body:has(>.bt-cv:not([hidden])) .lt-menu.bt-menu{z-index:930}", css)
        self.assertIn("bt-card-veil", js)
        self.assertIn("function openCard(", js)
        self.assertIn('label:"资料卡"', js)
        self.assertIn("data-bc=\"role_save\"", js)
        self.assertIn("data-bcm=\"ask_yes\"", js)

    def test_mobile_menu_includes_profile_card_entry(self):
        html = side_ui.menu_item({"id": "w1:p1"}, "tok")
        self.assertIn("bt-card-mi", html)
        self.assertIn("机器人资料卡", html)
        self.assertIn("bt-mi", html)

    def test_profile_js_replaces_placeholders_and_parses_cleanly(self):
        js = side_ui.js()
        self.assertNotIn("__IC__", js)
        self.assertNotIn("__LONG__", js)
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        res = subprocess.run(
            [node, "-e", "new Function(require('fs').readFileSync(0,'utf8'))"],
            input=sidebar.chat_js().encode("utf-8"),
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))

    def test_profile_drawer_accessibility_and_mobile_rules(self):
        self.assertIn('role="dialog"', profile_ui.HTML)
        self.assertIn('aria-modal="true"', profile_ui.HTML)
        self.assertIn("env(safe-area-inset-bottom)", profile_ui.CSS)
        self.assertIn("font-size:16px", profile_ui.CSS)
        self.assertIn(".bc-sm{height:30px", profile_ui.CSS)

    def test_profile_drawer_guards_esc_race_and_edit_draft(self):
        js = profile_ui.js()
        self.assertIn("function bcShut(){ltClose();", js)
        self.assertIn('document.querySelector("dialog[open],#cfm:not([hidden])")', js)
        self.assertIn("if(ltM){ltClose();return}", js)
        self.assertIn("if(bc.busy)return;", js)
        self.assertIn("if(bc!==who)return;", js)
        self.assertIn("if(who.editN||op===\"rule_add\"){", js)

    def test_duplicate_memo_entries_removed_and_chat_ask_bar_kept(self):
        js = sidebar.chat_js()
        css = sidebar.chat_css()
        self.assertNotIn("bf-memo", js)
        self.assertNotIn("bt-memo", js)
        self.assertNotIn("openMemo", js)
        self.assertNotIn('label:"规矩和笔记"', js)
        # 会话内「提议新规矩」确认条不受影响
        self.assertIn("btMemoAsk", js)
        self.assertIn(".bma{", css)
        notice = sidebar.memo_ui.chat_notice({"id": "w1:p1"}, {}, "tok", False)
        self.assertIn('id="bmAsk"', notice)

    def test_edit_avatar_name_and_switches_live_inside_drawer(self):
        js = sidebar.chat_js()
        self.assertIn("openCard(b.id,true)", js)
        self.assertNotIn("()=>openEdit(b)", js)
        self.assertIn('id="bc-edit-form"', js)
        self.assertIn('id="bc-name"', js)
        self.assertIn('id="bc-look"', js)
        self.assertIn('id="bc-pick"', js)
        self.assertIn('id="bc-nosleep"', js)
        self.assertNotIn("__LOOKS__", js)
        self.assertIn('if(!e.target.closest("#bc-edit-form"))return;\n  e.preventDefault();', js)
        self.assertIn("else if(bc===who)bcShut();", js)
        self.assertIn("who.ed!==ed", js)


if __name__ == "__main__":
    unittest.main()
