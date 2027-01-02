"""「启用番茄钟」开关：默认开、head 先套用、关掉藏胶囊和遮罩并重置计时、挂在设置「专注」分类。真浏览器另验。"""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.core import mirror_nav as nav, mirror_settings as stg
from tower_plugins.pomodoro import mirror_ui_pomo_toggle as pt


class PomoToggleTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        for src in (pt.HEAD, pt.JS):
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / "a.js"
                f.write_text(re.search(r"<script>(.*?)</script>", src, re.S)[1], encoding="utf-8")
                r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_only_zero_means_off(self):
        self.assertIn('localStorage.getItem("tn-pomo-on")==="0"', pt.HEAD)
        self.assertIn('checked></label>', pt.PANEL)  # 默认开

    def test_off_hides_capsule_and_mask_and_resets(self):
        self.assertIn("html[data-pomo-off] .tn-pomo,html[data-pomo-off] .tn-pomo-mask{display:none!important}", pt.CSS)
        self.assertIn('#tnPomo [data-pomo-act="reset"]', pt.JS)

    def test_wired_into_settings(self):
        focus = stg.PANEL.split('<section data-cat="focus"', 1)[1].split("</section>", 1)[0]
        self.assertLess(focus.index('id="tnPomoOn"'), focus.index("番茄钟</h4>"))
        tabs = nav.tabs("/")
        self.assertIn(pt.CSS, tabs)
        self.assertIn("__tnPomoOn", tabs)
        self.assertIn("dataset.pomoOff", stg.inject("<html><head></head><body></body></html>").split("</head>")[0])


if __name__ == "__main__":
    unittest.main()
