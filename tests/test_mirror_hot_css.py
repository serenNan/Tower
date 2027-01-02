"""免刷新换样式：整页自带的那份要认得出来、能被 /mirror/css 原样顶替。"""
import re
import unittest

from tests.test_share_guest_speed import native
from tower_app.features.web.chat import mirror_sessions_ui as sui
from tower_app.features.web.core import mirror_settings, mirror_ui_reload


class TestHotCssReplacesPageCss(unittest.TestCase):
    def test_served_css_contains_exactly_what_the_page_block_had(self):
        got = re.findall(r'<style id="mirror-page-css">(.*?)</style>', native(guest=False), re.S)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0], mirror_settings.scale(sui.page_css()))
        self.assertIn(got[0], mirror_ui_reload.current_css())

    def test_guest_page_keeps_a_single_plain_block(self):
        self.assertNotIn("mirror-page-css", native(guest=True))


if __name__ == "__main__":
    unittest.main()
