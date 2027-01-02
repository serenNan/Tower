"""设置弹层「App」分类：只读展示，数据全靠原生回填。真 App 另验。"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.core import mirror_settings as stg, mirror_ui_appinfo as appinfo


class AppPanelTests(unittest.TestCase):
    def test_category_in_settings(self):
        self.assertIn(("app", "App"), stg.CATS)
        self.assertIn('data-cat="app"', stg.PANEL)
        section = stg.PANEL.split('<section data-cat="app"', 1)[1].split("</section>", 1)[0]
        for i in ("tnAppServer", "tnAppState", "tnAppVersion", "tnAppCache", "tnAppRefresh"):
            self.assertIn(f'id="{i}"', section)

    def test_starts_unknown_and_greyed_without_app(self):
        # 没 App 时不编造数值：整块置灰、值保持占位，刷新钮仍然存在但不显示假数据
        self.assertIn('data-app-off="1"', appinfo.PANEL)
        self.assertIn("if(!ok){", appinfo.JS)
        self.assertIn("'—'", appinfo.JS)

    def test_bridge_sends_only_query(self):
        self.assertIn("type:'appInfo'", appinfo.JS)
        self.assertIn("send('query')", appinfo.JS)
        # 只读：网页不应发任何写入类 op
        for bad in ("'save'", "'set'", "'clear'", "'reset'"):
            self.assertNotIn(bad, appinfo.JS)

    def test_native_callback_fills_all_fields(self):
        self.assertIn("window.tnApp=function(payload)", appinfo.JS)
        for k in ("Server", "State", "Version", "Cache"):
            self.assertIn(f"put('{k}'", appinfo.JS)

    def test_wired_into_page(self):
        self.assertIn(appinfo.CSS, stg.CSS)
        self.assertIn(appinfo.JS, stg.JS)
        import tower_app.features.web.core.mirror_nav as nav
        self.assertIn('data-cat="app"', nav.tabs("/"))

    def test_prefs_button_only_in_new_shell(self):
        # 只有新壳有单独的设置页：别处藏着，点了也只是请外壳打开
        self.assertIn('id="tnAppPrefs" hidden', appinfo.PANEL)
        self.assertRegex(appinfo.JS, r"tnAppPrefs.*TowerLite|TowerLite.*tnAppPrefs")
        self.assertIn("{type:'settings',op:'open'}", appinfo.JS)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.js"
            f.write_text(re.search(r"<script>(.*?)</script>", appinfo.JS, re.S)[1], encoding="utf-8")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
