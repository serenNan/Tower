"""玻璃（mirror_ui_cc）作用域的真实回归：把页面真下发的 CSS 丢进 headless Chromium，量 computedStyle。

线上 /s 的 body 是 home tn-pad，旧选择器 body:not(.home):not(.emb):not(.nofl) 让 /s 上玻璃一条都不命中。
这里只锁那几个事实：/s 的两种 body（列表 home、会话无 class）桌面要玻璃；390px 手机抽屉打开才有雾和滤镜、
关闭态不留雾也不加滤镜且抽屉阴影还在；手机 /s 列表也要有可见雾层。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_cc as cc

# 页面真实下发的那份 CSS（mirror_sessions_ui.page_css() 最后拼的就是 mirror_ui_cc），骨架照 mirror_sessions.page()
PAGE = ("<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<style>{ui.page_css()}</style></head><body class='__CLS__'><div class='wrap'>"
        "<div class='side'><div class='hint'>x</div>会话 A</div><div class='main' id='main'>正文</div></div>"
        "<div class='scrim' id='scrim'></div></body></html>")

def alpha(color):
    """computedStyle 的背景色透明度：color(srgb r g b / a) 或 rgba(...) 都认。"""
    return float((re.search(r"/\s*([\d.]+)\)", color) or re.search(r",\s*([\d.]+)\)$", color) or [0, "1"])[1])


MEASURE = """()=>{const s=document.querySelector('.side'),w=document.querySelector('.wrap'),
cs=getComputedStyle(s),cw=getComputedStyle(w),r=s.getBoundingClientRect();
return {bgImg:cs.backgroundImage,bgColor:cs.backgroundColor,filter:cs.backdropFilter,
shadow:cs.boxShadow,wrapBg:cw.backgroundImage,fogWidth:parseFloat(cw.backgroundSize),w:r.width,h:r.height}}"""

SCRIPT = r'''
import json, sys
from playwright.sync_api import sync_playwright
page, out, cases, measure = json.load(open(sys.argv[1]))
res = {}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for name, (w, h, cls, dark) in cases.items():
        pg = b.new_page(viewport={"width": w, "height": h}, color_scheme="dark" if dark else "light")
        pg.set_content(page.replace("__CLS__", cls))
        res[name] = pg.evaluate(measure)
        if name == 'desktop_pane':
            for width in (190, 430, 90):
                pg.locator('.wrap').evaluate("(wrap, width) => wrap.style.setProperty('--preferred-left', width + 'px')", width)
                res[str(width)] = pg.evaluate(measure)
            pg.evaluate("document.documentElement.classList.add('mac-browser-open')")
            res['browser'] = pg.evaluate(measure)
            pg.evaluate("document.documentElement.classList.add('browser-side-folded')")
            res['folded'] = pg.evaluate(measure)
        pg.screenshot(path=out + "/" + name + ".png")
        pg.close()
    b.close()
print(json.dumps(res))
'''


class GlassStructuralTest(unittest.TestCase):
    def test_no_glass_selector_excludes_home(self):
        # :not(.home) 正是 /s 玻璃全线不命中的原因；.emb/.nofl 的排除要保留
        # 断言只用布尔形式，失败时别把整份 CSS 打出来
        self.assertFalse(":not(.home)" in cc.CSS, "玻璃选择器又排除了 .home，/s 会整页失效")
        for sel in ("body:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background:color-mix",
                    "body.sheet:not(.emb):not(.nofl) .wrap:has(>.side)>.side{",
                    "body.home:not(.emb):not(.nofl) .wrap:has(>.side)>.side{"):
            self.assertTrue(sel in cc.CSS, sel)

    def test_mobile_glass_block_never_sets_box_shadow(self):
        # 抽屉抬升阴影在 mirror_ui_kit，被玻璃块写到会削掉；降级块也只回实色、清滤镜
        start = cc.CSS.index("@media (orientation:portrait),(max-width:820px){")
        block = cc.CSS[start:cc.CSS.index("/* 手机：Git 状态行", start)]
        self.assertIn("body.sheet:", block)
        self.assertIn("body.home:", block)
        self.assertFalse("box-shadow" in block, "手机玻璃块写了 box-shadow，会削掉抽屉阴影")


class GlassComputedStyleTest(unittest.TestCase):
    """真浏览器量 computedStyle + 留截图：桌面浅/深色、390px 抽屉关/开、手机列表页。"""

    CASES = {"desktop_light": [1280, 800, "home tn-pad", False],
             "desktop_dark": [1280, 800, "home tn-pad", True],
             "desktop_pane": [1280, 800, "", False],
             "phone_closed": [390, 844, "tn-pad", False],
             "phone_sheet": [390, 844, "sheet tn-pad", False],
             "phone_list": [390, 844, "home tn-pad", False]}
    CANDIDATES = [Path.home() / ".claude/skills/.venv/bin/python", Path.home() / ".Codex/skills/.venv/bin/python"]

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="glass-"))  # 临时目录，不落仓库
        (cls.tmp / "job.json").write_text(json.dumps([PAGE, str(cls.tmp), cls.CASES, MEASURE]))
        (cls.tmp / "run.py").write_text(SCRIPT)

    def measure(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":  # tests/run_all.py 日常全量默认置 1
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真 Chrome")
        py = next((p for p in self.CANDIDATES if p.is_file()), None)
        if py is None:
            self.skipTest("没有带 playwright 的本地 venv")
        run = subprocess.run([str(py), str(self.tmp / "run.py"), str(self.tmp / "job.json")],
                             text=True, capture_output=True, timeout=180)
        self.assertEqual(run.returncode, 0, run.stderr[-800:])
        got = json.loads(run.stdout)
        self.shots = self.tmp
        return got

    def test_desktop_s_page_has_glass_both_schemes(self):
        got = self.measure()
        for name in ("desktop_light", "desktop_dark", "desktop_pane"):  # /s 列表、/s 会话、深色
            self.assertIn("blur(", got[name]["filter"], name)
            self.assertLess(alpha(got[name]["bgColor"]), 1, name)  # 侧栏半透明，透出背后雾层
            self.assertNotEqual(got[name]["wrapBg"], "none", name)           # 雾层铺在 .wrap 上
            self.assertAlmostEqual(got[name]["w"], got[name]["fogWidth"], delta=1, msg=name)
        for preferred, actual in ((190, 190), (430, 430), (90, 160)):
            sample = got[str(preferred)]
            self.assertAlmostEqual(sample["w"], actual, delta=1)
            self.assertAlmostEqual(sample["fogWidth"], sample["w"], delta=1)
        self.assertAlmostEqual(got['browser']['fogWidth'], got['browser']['w'], delta=1)
        self.assertEqual(got['folded']['wrapBg'], 'none')

    def test_phone_drawer_glass_only_when_open(self):
        got = self.measure()
        closed = got["phone_closed"]
        self.assertEqual(closed["filter"], "none")       # 关闭态没滤镜
        self.assertEqual(closed["bgImg"], "none")        # 也没雾层
        self.assertIn("0px -8px", closed["shadow"])      # 抽屉抬升阴影还在
        sheet = got["phone_sheet"]
        self.assertIn("blur(", sheet["filter"])
        self.assertNotEqual(sheet["bgImg"], "none")
        self.assertIn("0px -8px", sheet["shadow"])       # 玻璃块没削掉阴影
        self.assertLess(sheet["h"], 844)                 # 只有抽屉，不是整页滤镜
        listed = got["phone_list"]
        self.assertNotEqual(listed["bgImg"], "none")   # 手机 /s 列表也有雾
        self.assertEqual(listed["filter"], "none")     # 但列表是铺满全屏的，不加滤镜

    def test_screenshots_written_for_review(self):
        self.measure()
        for name in self.CASES:
            self.assertTrue((self.tmp / f"{name}.png").is_file(), name)
        print(f"\n截图目录：{self.tmp}")


if __name__ == "__main__":
    unittest.main()
