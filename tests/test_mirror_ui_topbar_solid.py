"""整页滚动的页（问题记录、待办、手机看板、公司……）在三套背景主题下，顶栏要垫不透的底色，滚上来的字不叠在标题上；会话页自己有外壳，顶栏照旧透出背景。
窄屏的导航横在底部，内容从它下面滚过，同样要不透。真浏览器里量。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests import test_mirror_nav_perf as perf
from tests.feature_file import needs, plugin
from tests import _theme_fixtures as theme_fx

ROWS = "".join(f"<p>第 {n} 条</p>" for n in range(80))
LOOK = """await page.emulateMedia({colorScheme:SCHEME});return await page.evaluate(()=>{scrollTo(0,400);const e=document.querySelector('.bar'),s=getComputedStyle(e),c=document.createElement('canvas').getContext('2d');
c.fillStyle=s.backgroundColor;c.fillRect(0,0,1,1);return {滚了:scrollY>300,顶:Math.round(e.getBoundingClientRect().top),不透:c.getImageData(0,0,1,1).data[3],图:s.backgroundImage,分隔线:parseFloat(s.borderBottomWidth)}})"""


def page(skin, body):
    return (f'<!doctype html><html data-skin="{skin}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<style>{plugin('issues', 'mirror_issues_ui').CSS + theme_fx.all_skins_css()}</style><body class="tn-pad"><header class="bar"><b class="ttl">问题记录</b></header>{body}</body></html>')

NAV = """return await page.evaluate(async()=>{const h=document.documentElement,out=[];scrollTo(0,400);const c=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
for(const skin of ['default','opus','starry','tivano'])for(const theme of ['light','dark'])for(const wash of ['0','.5','1']){h.dataset.skin=skin;h.dataset.theme=theme;h.style.setProperty('--tn-bg-wash',wash);
await new Promise(r=>requestAnimationFrame(r));const e=document.querySelector('.tn'),s=getComputedStyle(e),b=e.getBoundingClientRect();c.clearRect(0,0,1,1);c.fillStyle=s.backgroundColor;c.fillRect(0,0,1,1);const l=document.createElement('canvas').getContext('2d');l.fillStyle=s.borderTopColor;l.fillRect(0,0,1,1);
out.push([skin,theme,wash,Math.round(innerHeight-b.bottom),b.width===innerWidth,c.getImageData(0,0,1,1).data[3],parseFloat(s.borderTopWidth),l.getImageData(0,0,1,1).data[3]>0])}return out})"""


@unittest.skipUnless(perf.NODE, "需要 node")
@needs('issues')
class TopbarSolidTest(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def test_scrolling_pages_have_an_opaque_topbar(self):
        for skin in ("default", "opus", "starry", "tivano"):
            for scheme in ("light", "dark"):
                got = self.run_browser(LOOK.replace("SCHEME", f"'{scheme}'"), {"width": 390, "height": 844}, page(skin, ROWS), phone=True)
                self.assertEqual(got, {"滚了": True, "顶": 0, "不透": 255, "图": "none", "分隔线": 1}, (skin, scheme))

    def test_session_shell_keeps_the_see_through_topbar(self):
        for skin in ("opus", "starry", "tivano"):
            got = self.run_browser(LOOK.replace("SCHEME", "'dark'"), {"width": 390, "height": 844}, page(skin, f'<div class="wrap">{ROWS}</div>'), phone=True)
            self.assertEqual(got["不透"], 0, skin)

    def test_bottom_nav_is_opaque_wherever_it_lies_at_the_bottom(self):
        nav = ROWS + '<nav class="tn"><a href="/s" aria-current="page">会话</a><a href="/todo">待办</a></nav>'
        for width, height in ((390, 844), (844, 390), (880, 600)):  # 手机竖着、横着、窄窗口；900 起导航挪到左边
            for got in self.run_browser(NAV, {"width": width, "height": height}, page("default", nav), phone=width < 600):
                self.assertEqual(got[3:], [0, True, 255, 1, True], (width, got))


if __name__ == "__main__":
    unittest.main()
