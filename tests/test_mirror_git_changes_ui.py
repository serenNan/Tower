"""Git 改动前端的接线：数据源是 /gitchanges、带 sig、切会话清状态、入口统一、二进制与截断有说明。
行为用例（重取、409、上/下一个）在 tests/test_mirror_ui_git_panel.py。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_diff as diff
import tower_plugins.git_changes.mirror_ui_git as capsule
import tower_plugins.git_changes.mirror_ui_git_panel as panel


class GitUiTest(unittest.TestCase):
    def test_list_and_patch_come_from_gitchanges_with_sig(self):
        js = panel.PANEL_JS
        self.assertIn('"/gitchanges"', js)
        self.assertIn('"/gitchanges/"+w.group', js)
        self.assertIn('"?sig="+encodeURIComponent(GV.sig)', js)
        for label in ("已暂存", "未暂存", "未跟踪"):
            self.assertIn(label, js)
        from tower_app.features.web.chat.mirror_ui_railsec import RAILSEC_JS
        self.assertIn("RAIL_EXT.railHtml", RAILSEC_JS)  # 右栏「改动」分区经 RAIL_EXT 接入 Git 面板

    def test_session_switch_resets_state_and_guards_stale(self):
        self.assertIn("RAIL_EXT.reset()", diff.DIFF_JS.split("mounts.push(")[-1])
        seg = panel.PANEL_JS.split("function loadGit(")[1].split("function tgAfterList(")[0]
        self.assertIn("p0!==P", seg)
        self.assertIn("q!==TGQ", seg)

    def test_every_entry_goes_through_show_files(self):
        self.assertIn("showFiles()", capsule.JS)
        seg = panel.PANEL_JS.split("function showFiles(")[1].split("loadGit(")[0]
        self.assertIn("RAIL()", seg)
        self.assertIn('setView("files")', seg)

    def test_binary_truncation_and_net_diff_notes(self):
        js = diff.DIFF_JS
        self.assertIn("二进制文件", js)
        self.assertIn("文件太大", js)
        self.assertIn("!git&&f.hunks.length>1", js)  # 「改过多次」只说给会话编辑记录，不说给 Git 的净 diff


if __name__ == "__main__":
    unittest.main()
