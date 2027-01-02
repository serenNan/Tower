"""选字批注浮层的失焦收起：会话页左侧阅读区的「✎ 批注」钮、独立 /docs 阅读器的「批注」钮。
真 Chromium 跑（没装 playwright 就跳过）：选中后点别处 / 焦点离开 iframe / 窗口失焦 / 选区清空，浮层都要立刻收；
正在批注小输入框里打字时，这些失焦事件不能把输入框收掉。"""
import json
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_pendpop as pop
import tower_plugins.docs.mirror_ui_docpane as dp
from tests.test_mirror_nav import Pages

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

DOC = {"key": "tower/#1 方案.md", "url": "/doc", "title": "方案 X", "mt": 1, "unread": False}
SHELL = """<!doctype html><meta charset="utf-8"><style>body{margin:0;height:100vh}.wrap{display:flex;height:100vh}.side{width:300px}#main{flex:1}</style>
<div class="wrap"><aside class="side"></aside><main id="main"><div class="cw"></div></main></div>
<button id="docbtn" data-docs='__DOCS__'>讲解页</button>
<script>var hooks=[],mounts=[],P="a",$=function(i){return document.getElementById(i)},t=document.createElement("textarea");document.body.appendChild(t);
window.added=[];window.tnComposer={can:function(){return true},addQuote:function(a,b,c){added.push([a,b,c]);return true}};</script>
<script>__POP__</script><script>__DP__</script>
<script>mounts.forEach(function(f){f()})</script>"""
INNER = "<!doctype html><meta charset='utf-8'><body style='font:20px sans-serif;padding:40px'><p id='p'>这一句要改成别的说法。</p><p>第二段不相干的文字。</p>"


def shell():
    return (SHELL.replace("__DOCS__", json.dumps([DOC], ensure_ascii=False)).replace("__POP__", pop.POP_JS).replace("__DP__", dp.DP_JS))


@unittest.skipIf(sync_playwright is None, "需要 playwright")
class DocpaneBlur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.b = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.pw.stop()

    def setUp(self):
        ctx = self.b.new_context(viewport={"width": 1280, "height": 800})
        self.addCleanup(ctx.close)
        ctx.add_init_script("try{localStorage.setItem('tower-docpane-sessions',JSON.stringify({a:{o:1,t:1}}))}catch(e){}")
        pg = self.pg = ctx.new_page()
        pg.route("http://localhost/p", lambda r: r.fulfill(body=shell(), content_type="text/html; charset=utf-8"))
        pg.route("http://localhost/doc**", lambda r: r.fulfill(body=INNER, content_type="text/html; charset=utf-8"))
        pg.goto("http://localhost/p")
        pg.wait_for_selector("iframe.dpf")
        self.fr = pg.frame_locator("iframe.dpf")
        self.fr.locator("#p").wait_for()

    def pick(self):
        """真鼠标三击选中一段（焦点进 iframe），等浮层出来。"""
        self.fr.locator("#p").click(click_count=3)
        self.pg.wait_for_selector(".tnannot:not([hidden])", timeout=3000)

    def shown(self):
        return self.pg.evaluate("(function(){var b=document.querySelector('.tnannot');return !!b&&!b.hidden})()")

    def gone(self):
        self.pg.wait_for_timeout(60)  # 「立刻」：远小于选区事件的 120ms 防抖
        return not self.shown()

    def test_pick_shows_button(self):
        self.pick()
        self.assertTrue(self.shown())

    def test_click_elsewhere_in_page_hides_it(self):
        self.pick()
        self.pg.mouse.click(1000, 600)  # 会话栏空白
        self.assertTrue(self.gone())

    def test_focus_leaving_iframe_hides_it(self):
        self.pick()
        self.pg.evaluate("t.focus()")  # 焦点去了主页面的输入框，iframe 里的选区还亮着
        self.assertTrue(self.gone())

    def test_window_blur_hides_it(self):
        self.pick()
        self.pg.evaluate("window.dispatchEvent(new Event('blur'))")  # 切到别的 pane / 别的 App
        self.assertTrue(self.gone())

    def test_selection_cleared_hides_it(self):
        self.pick()
        self.fr.locator("#p").evaluate("getSelection().removeAllRanges()")
        self.pg.wait_for_timeout(300)
        self.assertFalse(self.shown())

    def test_typing_in_annot_input_not_closed_by_blur(self):
        self.pick()
        self.pg.click(".tnannot")
        self.assertTrue(self.pg.locator(".pdpop .pdin").is_visible())
        self.pg.keyboard.type("改成 X")
        self.pg.evaluate("window.dispatchEvent(new Event('blur'))")
        self.pg.evaluate("document.querySelector('iframe.dpf').contentWindow.dispatchEvent(new Event('blur'))")
        self.pg.wait_for_timeout(300)  # 过了选区防抖，浮层也不能冒出来或把输入框弄没
        self.assertTrue(self.pg.locator(".pdpop .pdin").is_visible())
        self.assertEqual(self.pg.input_value(".pdpop .pdin"), "改成 X")
        self.pg.keyboard.press("Enter")
        self.assertEqual(self.pg.evaluate("added"), [["这一句要改成别的说法。", "改成 X", "方案 X"]])


@unittest.skipIf(sync_playwright is None, "需要 playwright")
class ReaderBlur(Pages):
    """独立 /docs 阅读器（真服务）：iframe 里选字出「批注」钮，失焦要收。"""
    NAME = "#9 批注 · 方案.md"

    def setUp(self):
        super().setUp()
        (self.h / self.NAME).write_text("<!-- 讲解页 -->\n# #9 批注 · 方案\n\n## 结论\n\n这一句要改成别的说法。\n\n另一段文字。\n", encoding="utf-8")
        self.pw = sync_playwright().start()
        self.addCleanup(self.pw.stop)
        b = self.pw.chromium.launch()
        self.addCleanup(b.close)
        self.pg = b.new_page(viewport={"width": 1280, "height": 800})
        self.pg.goto("http://" + self.host + "/docs/r?doc=" + urllib.parse.quote("tower/" + self.NAME))
        self.fr = self.pg.frame_locator("iframe.fr")
        self.fr.get_by_text("这一句要改成别的说法。").wait_for(timeout=8000)

    def pick(self):
        self.fr.get_by_text("这一句要改成别的说法。").click(click_count=3)
        self.pg.wait_for_selector("#an-fab:not([hidden])", timeout=3000)

    def gone(self):
        self.pg.wait_for_timeout(60)
        return self.pg.evaluate("document.getElementById('an-fab').hidden")

    def test_pick_then_click_elsewhere_hides_fab(self):
        self.pick()
        self.pg.mouse.click(1200, 30)  # 顶栏空白
        self.assertTrue(self.gone())

    def test_pick_then_focus_leaves_iframe_hides_fab(self):
        self.pick()
        self.pg.evaluate("document.body.tabIndex=-1;document.body.focus()")
        self.assertTrue(self.gone())

    def test_pick_then_window_blur_hides_fab(self):
        self.pick()
        self.pg.evaluate("window.dispatchEvent(new Event('blur'))")
        self.assertTrue(self.gone())


if __name__ == "__main__":
    unittest.main()
