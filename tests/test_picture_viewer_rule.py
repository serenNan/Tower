"""站内图片一律页内放大，不许用新窗口打开：桌面 App 会把站内新窗口装进当前窗口，图片顶掉整页、没有退出按钮。"""
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
ANCHOR = re.compile(r"""<a\b[^<]{0,300}?target=\\?["']?_blank[^<]{0,200}?<img""", re.S)  # 引号、换行、字符串拼接都可能夹在中间
SCRIPT = re.compile(r"""\b(?:im|img|image|shot|photo|pic|thumb)\w*\.(?:addEventListener\(\s*["']click|onclick)[^;]{0,120}?window\.open\(""", re.I)


def violations(source):
    return [source.count("\n", 0, m.start()) + 1 for rx in (ANCHOR, SCRIPT) for m in rx.finditer(source)]


class PictureViewerRule(unittest.TestCase):
    def test_no_page_opens_pictures_in_a_new_window(self):
        files = subprocess.run(["git", "ls-files", "tower_app", "tower_plugins", "skills/central-hub/scripts"], cwd=ROOT, check=True,
                               capture_output=True, text=True).stdout.split("\n")
        bad = [f"{f}:{line}" for f in files if f.endswith((".py", ".js", ".html")) and (ROOT / f).exists()
               for line in violations((ROOT / f).read_text(encoding="utf-8"))]
        self.assertEqual(bad, [], "图片别用新窗口打开，用共用的看大图：写法见 tower_app/features/web/core/mirror_ui_viewer.py 文件头")

    def test_owner_and_guest_pages_both_carry_the_shared_viewer(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        from tower_app.features.web.core import mirror_settings, mirror_ui_viewer
        with mock.patch.object(mirror_sessions, "sessions", return_value=None):
            guest = mirror_sessions.page(guest=True)
        self.assertEqual(guest.count(mirror_ui_viewer.HEAD), 1)
        self.assertEqual(mirror_settings.inject("<html><head></head><body></body></html>").count("window.tnViewer={"), 1)

    def test_catches_the_three_real_mistakes(self):
        for was in (
                '''shots += f'<a href="{url}" target="_blank" rel="noopener"><img data-src="{url}" alt="单子截图"></a>\'''',  # 接单页
                '''thumbs += (f'<figure class="ip-shot"><a href="{url}" target="_blank" rel="noopener noreferrer">'
                   f'<img src="{url}" alt="问题截图" loading="lazy"></a></figure>')''',  # 问题记录页
                '''im.addEventListener('click',function(){window.open(src,'_blank','noopener')});'''):  # 访客私聊
            with self.subTest(was=was):
                self.assertTrue(violations(was))

    def test_ordinary_new_window_links_are_fine(self):
        for ok in ('''<a href="{url}" target="_blank" rel="noopener">新窗打开 ↗</a><img src="x">''',
                   '''b.onclick=function(){window.open(x.url,"_blank","noopener")}''',
                   '''<a class="shot" href="{url}"><img src="{url}"></a>'''):
            with self.subTest(ok=ok):
                self.assertEqual(violations(ok), [])


if __name__ == "__main__":
    unittest.main()
