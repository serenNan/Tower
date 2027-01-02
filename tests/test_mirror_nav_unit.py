"""公共导航纯单元测试；HTTP 页面覆盖保留在 test_mirror_nav。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_nav as nav
Q = "w1%3Ap1"

def links(h):
    """只数导航那一段：设置面板也跟着导航一起输出，里面有自己的链接。"""
    return re.search(r'<nav class="tn.*?</nav>', h, re.S)[0].count('<a href="/')


class TestNavUnit(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_ISSUES_DIR': self.enterContext(tempfile.TemporaryDirectory())}))

    def test_no_board_entry(self):
        h = nav.tabs("/s")
        self.assertNotIn('href="/"', h)
        self.assertNotIn("<span>看板</span>", h)
        first = '["/s","/'  # 后面接哪一页看装了哪些插件
        self.assertIn('"urls":' + first, h)                # speculationrules 与 hover 预热列表都不再预热 /
        self.assertIn(first, h)
        for part in nav._speculation(nav._hidden(set())):
            self.assertNotIn('"/",', part)
            self.assertIn(part, h)
        self.assertEqual(nav.tabs("/").count("aria-current"), 0)  # 不在导航里的页：无高亮但不报错
        import tower_app.features.web.core.mirror_route_table as routes
        self.assertEqual(routes.GET_EXACT["/"], "_g_home")  # 初始首页默认重定向到会话界面 /s
        self.assertEqual(routes.GET_EXACT["/b"], "_g_home")  # 看板页已下线，旧地址回会话列表

    def test_no_extra_session_board_link(self):
        names = {n for _, n, _ in nav.TABS}
        self.assertNotIn("会话看板", names)
        for cur, sec in (("/", False), ("/s", False), ("/quota", False), ("/s/" + Q, True)):
            with self.subTest(cur=cur, sec=sec):
                h = nav.tabs(cur, sec)
                self.assertNotIn('aria-label="会话看板"', h)
                self.assertNotIn("会话看板", h)
                self.assertNotIn(f'href="/s/{Q}"', h)
                self.assertEqual(h.count('<nav class="tn'), 1)
                for href, label, _ in nav.visible_tabs():
                    self.assertIn(f'<a href="{href}"', h, href)
                    self.assertIn(f'aria-label="{label}"', h, label)
                    self.assertIn(f"<span>{label}</span>", h, label)
                self.assertEqual(links(h), len(nav.visible_tabs()), cur)
                for c in (nav.head(cur, "/s" if sec else None),):
                    self.assertNotIn("会话看板", c)
                    for href, label, _ in nav.visible_tabs():
                        self.assertIn(f'<a href="{href}"', c, href)
                        self.assertIn(f"<span>{label}</span>", c, label)

    def test_css_rules(self):
        self.assertIn("@media (max-width:899px){.tn.sec{display:none}", nav.CSS)  # 窄屏二级页面藏标签栏
        self.assertIn("env(safe-area-inset-bottom)", nav.CSS)
        self.assertIn("@media (min-width:900px){body{margin-left:64px}", nav.CSS)  # 宽屏：body 让出竖条
        self.assertIn(".tn{position:fixed;left:0;top:0;bottom:0", nav.CSS)  # 宽屏：左侧全高竖条
        self.assertIn("flex-direction:column", nav.CSS.split("min-width:900px")[1])
        for rule in re.findall(r"([^{}]*)\{[^{}]*visibility:hidden", nav.CSS):
            self.assertNotRegex(rule, r"\.ttl|\.bar\b|header")  # 顶栏标题不再藏
        self.assertIn(".bk{display:none}", nav.CSS)
        self.assertIn("@media (max-width:899px){.tn a.sb{display:none}", nav.CSS)  # 手机底栏带名字，只藏「总管」
