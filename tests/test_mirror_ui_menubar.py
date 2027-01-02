"""设置弹层「App」分类里的顶部菜单栏图标开关：默认置灰，经原生桥双向同步。"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.core import mirror_settings as stg, mirror_ui_menubar as menubar


class MenuBarPanelTests(unittest.TestCase):
    def test_switch_in_app_section(self):
        section = stg.PANEL.split('<section data-cat="app"', 1)[1].split("</section>", 1)[0]
        self.assertIn('id="tnMenuBarOn"', section)
        self.assertIn('data-mb-off="1"', section)
        self.assertIn('disabled', section)

    def test_bridge_protocol_and_callback(self):
        self.assertIn("type:'menuBar'", menubar.JS)
        self.assertIn("window.tnMenuBar=function(state)", menubar.JS)
        self.assertIn("send('query')", menubar.JS)
        self.assertIn("t.checked?'show':'hide'", menubar.JS)

    def test_wired_into_settings(self):
        self.assertIn(menubar.CSS, stg.CSS)
        self.assertIn(menubar.JS, stg.JS)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "mb.js"
            f.write_text(re.search(r"<script>(.*?)</script>", menubar.JS, re.S)[1], encoding="utf-8")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
