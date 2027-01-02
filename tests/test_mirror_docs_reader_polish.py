"""讲解页阅读器内部小修（乙组 1–10）：CSS 字符串断言 + node 跑纯函数 + Playwright 跑页面行为（没装就跳过）。"""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.docs.mirror_docs_find as find
import tower_plugins.docs.mirror_docs_js as js
import tower_plugins.docs.mirror_docs_pure as pr
import tower_plugins.docs.mirror_docs_ui as ui
import tower_plugins.docs.mirror_live as live
import tower_app.features.web.core.mirror_mdpage as mdpage
from tests.test_mirror_nav import Pages

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

NODE = shutil.which("node")
MD = """<!-- 讲解页 -->
# #X 标题

## 结论

跳 [去依据](#依据) 和 [去要拍](#要你拍的事)。

## 要你拍的事

1. 合并：合（建议）/ 不合
2. 重启：现在 / 晚点

## 依据

```diff
@@ -1,2 +1,2 @@
-old line
+new line
 same
```

| 列一 | 列二 | 列三 | 列四 |
|-|-|-|-|
| a | b | c | d |

<details><summary>附录</summary>

## 结论

藏在折叠里的 needle 内容

</details>
"""


def page(extra="", md=None):
    return live.inject(mdpage.render((md or MD).encode()), None, True).decode().replace("</body>", extra + "</body>")


def node(code, env=None):
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20, env={**os.environ, **(env or {})})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def pure(expr, env=None):
    src = js.JS.split("var D=", 1)[1].split("function sheet(", 1)[0]
    return node("var D={now:0,live:[],hist:{closed:[],plain:[]},arch:[],cab:[]},location={search:\"\"},document={getElementById:function(){return{textContent:'{\"now\":0,\"live\":[],\"hist\":{\"closed\":[],\"plain\":[]},\"arch\":[],\"cab\":[]}'}}},matchMedia=function(){return{matches:false}};"
                "var " + "D=" + src + "console.log(JSON.stringify(" + expr + "))", env)


class Css(unittest.TestCase):
    def test_1_mobile_reading_moves_floats_below_bar(self):  # 番茄钟/待你指示浮层不压顶栏「目录」
        m = re.search(r"@media \(max-width:899px\)\{[^}]*body\.reading \.tn-pomo\[data-host=\"float\"\][^{]*\{[^}]*top:[^}]*!important", ui.CSS)
        self.assertTrue(m, "手机阅读态要把浮着的番茄钟下移")
        self.assertIn('body.reading .wlg[data-at="float"]', ui.CSS)

    def test_6_tables_have_scroll_fade(self):
        self.assertIn("background-attachment:local", mdpage.render(MD.encode()).decode())
        self.assertIn("background-attachment:local", live.EMBED_CSS)

    def test_7_embed_code_scrolls_not_wraps(self):
        self.assertNotIn("pre-wrap", live.EMBED_CSS)
        self.assertNotIn("break-word", live.EMBED_CSS.split("pre{")[1].split("}")[0])

    def test_bars_only_clears_find_marks(self):
        self.assertIn("TnFind.clear(fd)", js.JS.split("function barsOnly(")[1].split("function nvShow(")[0])

    def test_8_poll_interval_is_slow(self):
        m = re.search(r"setInterval\(refresh,(\d+)\)", js.JS)
        self.assertTrue(m and int(m.group(1)) >= 15000)
        self.assertIn("mirror-det:", live.SCRIPT)  # 刷新保留 details 展开态

    def test_9_badge_not_shown_in_narrow_embed(self):
        self.assertIn("emb&&innerWidth<900", live.SCRIPT)

    def test_9_decide_card_folded_on_narrow(self):
        src = (Path(__file__).resolve().parents[1] / "tower_app/features/web/chat/mirror_decide.py").read_text(encoding="utf-8")
        self.assertIn("innerWidth>=900", src)


class Slug(unittest.TestCase):
    def test_3_headings_get_stable_ids(self):
        out = mdpage.render(MD.encode()).decode()
        self.assertIn('<h2 id="结论">', out)
        self.assertIn('<h2 id="结论-2">', out)  # 重名加序号
        self.assertIn('<h2 id="要你拍的事">', out)
        self.assertIn('href="#%E4%BE%9D%E6%8D%AE"', out)
        self.assertIn('<h2 id="hello-world">', mdpage.render(b"## Hello, World!\n").decode())

    def test_5_ask_section_wrapped(self):
        out = mdpage.render(MD.encode()).decode()
        a = out.index('<section class="ask">')
        self.assertLess(a, out.index("要你拍的事"))
        self.assertLess(out.index("要你拍的事"), out.index("</section>"))
        self.assertLess(out.index("</section>"), out.index('<h2 id="依据">'))  # 到下一个 h2 为止
        self.assertEqual(out.count('<section class="ask">'), 1)
        self.assertEqual(mdpage.render("## 结论\n\nx\n".encode()).decode().count("<section"), 0)


@unittest.skipUnless(NODE, "没装 node")
class Pure(unittest.TestCase):
    def test_2_open_ancestors(self):
        r = node("""var s=require("fs").readFileSync(0,"utf8");eval(s);
var a={tagName:"DETAILS",open:false,parentElement:null},b={tagName:"DIV",parentElement:a},c={tagName:"DETAILS",open:false,parentElement:b},h={tagName:"H2",parentElement:c};
openAncestors(h);console.log(JSON.stringify([a.open,c.open]))""".replace('require("fs").readFileSync(0,"utf8")', json.dumps(pr.PURE)))
        self.assertEqual(r, [True, True])
        self.assertIn("openAncestors(", js.JS.split("function jump(")[1].split("function nav(")[0])

    def test_4_full_title_and_stamp(self):
        self.assertEqual(pure('fullTitle({key:"tower/#D 待指示列表 · 方案.md",title:"方案"})'), "#D 待指示列表 · 方案")
        self.assertEqual(pure('fullTitle({key:"a/b.html",title:"b"})'), "b")
        self.assertEqual(pure("stamp(1794919281)", {"TZ": "Asia/Shanghai"}), "11-17 20:41")
        body = pure('(function(){var d={key:"tower/#D 方案.md",title:"方案",url:"/f/x",mt:1794919281};return reader({name:"n",s:null,docs:[d]})})()', {"TZ": "Asia/Shanghai"})
        self.assertIn('<b title="#D 方案">#D 方案</b>', body)
        self.assertIn("11-17 20:41", body)

    def test_8_new_keys_and_keep_index(self):
        self.assertEqual(pure('newKeys(["a","b"],[{key:"c"},{key:"a"},{key:"b"}])'), ["c"])
        self.assertEqual(pure('newKeys(null,[{key:"c"}])'), [])  # 第一次没有基线不报
        self.assertEqual(pure('keepIdx("b",[{key:"c"},{key:"a"},{key:"b"}],1)'), 2)
        self.assertEqual(pure('keepIdx("zz",[{key:"c"}],0)'), 0)


@unittest.skipUnless(sync_playwright, "没装 playwright")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.b = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.pw.stop()

    def open(self, w=390, extra="", md=None):
        ctx = self.b.new_context(viewport={"width": w, "height": 800})
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="http://localhost")
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        pg.route("http://localhost/p", lambda r: r.fulfill(body=page(extra, md), content_type="text/html; charset=utf-8"))
        pg.goto("http://localhost/p")
        pg.wait_for_timeout(200)
        return pg

    def test_5_ask_items_have_copy_buttons(self):
        pg = self.open()
        btns = pg.locator(".ask li .cpb")
        self.assertEqual(btns.count(), 2)
        btns.nth(0).click()
        pg.wait_for_timeout(150)
        self.assertEqual(pg.evaluate("navigator.clipboard.readText()"), "合并：合（建议）/ 不合")
        self.assertIn("已复制", btns.nth(0).inner_text())

    def test_5_copy_falls_back_without_clipboard_api(self):
        pg = self.open()
        pg.evaluate("Object.defineProperty(navigator,'clipboard',{value:undefined,configurable:true});window.__c=0;var o=document.execCommand;document.execCommand=function(c){if(c==='copy')window.__c++;return true}")
        pg.locator(".ask li .cpb").nth(1).click()
        pg.wait_for_timeout(150)
        self.assertEqual(pg.evaluate("window.__c"), 1)

    def test_7_code_block_copy_scroll_and_diff_colors(self):
        pg = self.open()
        self.assertEqual(pg.locator("pre .dl.a").count(), 1)
        self.assertEqual(pg.locator("pre .dl.d").count(), 1)
        self.assertEqual(pg.locator("pre .dl.h").count(), 1)
        self.assertEqual(pg.evaluate("getComputedStyle(document.querySelector('pre')).whiteSpace"), "pre")
        pg.locator(".pw .cpb").click()
        pg.wait_for_timeout(150)
        self.assertIn("+new line", pg.evaluate("navigator.clipboard.readText()"))

    def test_5_ask_without_list_copy_button_at_section_end(self):
        pg = self.open(md="# T\n\n## 要你拍的事\n\n直接拍板，不用列表。\n\n## 依据\n\nx\n")
        self.assertEqual(pg.inner_text(".ask > h2"), "要你拍的事")  # 标题文字不被按钮污染
        self.assertEqual(pg.locator(".ask > .cpb").count(), 1)
        self.assertEqual(pg.evaluate("document.querySelector('.ask').lastElementChild.className"), "cpb")
        pg.locator(".ask > .cpb").click()
        pg.wait_for_timeout(150)
        self.assertEqual(pg.evaluate("navigator.clipboard.readText()"), "直接拍板，不用列表。")

    def test_6_table_scrolls_sideways(self):
        pg = self.open(320)
        self.assertGreater(pg.evaluate("(function(){var t=document.querySelector('table');return t.scrollWidth-t.clientWidth})()"), 0)
        self.assertEqual(pg.evaluate("document.documentElement.scrollWidth<=innerWidth"), True)

    def test_3_anchor_link_scrolls(self):
        pg = self.open()
        pg.evaluate("document.querySelector('a[href^=\"#%E4%BE%9D\"]').click()")
        pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("decodeURIComponent(location.hash)"), "#依据")
        self.assertTrue(pg.evaluate("!!document.getElementById('依据')"))

    def test_10_find_highlights_and_steps(self):
        pg = self.open()
        pg.evaluate(find.API + ';window.TnFind=TnFind')
        n = pg.evaluate("window.TnFind.run(document,'needle')")
        self.assertEqual(n, 1)
        self.assertEqual(pg.locator("mark.fnd").count(), 1)
        self.assertTrue(pg.evaluate("document.querySelector('details').open"))  # 命中在折叠里要先展开
        self.assertEqual(pg.evaluate("window.TnFind.run(document,'结论')"), 2)  # 两个标题
        pg.evaluate("window.TnFind.step(document,1)")
        self.assertEqual(pg.locator("mark.fnd.cur").count(), 1)
        pg.evaluate("window.TnFind.clear(document)")
        self.assertEqual(pg.locator("mark.fnd").count(), 0)


@unittest.skipUnless(sync_playwright, "没装 playwright")
class Real(Pages):
    """真起镜像服务 + 真阅读器：目录跳进折叠块、刷新后折叠展开态保留。"""
    NAME = "#9 阅读器 · 方案.md"

    def setUp(self):
        super().setUp()
        (self.h / self.NAME).write_text(
            "<!-- 讲解页 -->\n# #9 阅读器 · 方案\n\n## 结论\n\n一句话。\n\n## 改了什么\n\n模块说明。\n\n"
            "<details><summary>展开细则</summary>\n\n## 判据细则\n\n藏起来的细则内容\n\n</details>\n", encoding="utf-8")
        self.pw = sync_playwright().start()
        self.addCleanup(self.pw.stop)
        b = self.pw.chromium.launch()
        self.addCleanup(b.close)
        self.pg = b.new_page(viewport={"width": 390, "height": 800})
        self.base = "http://" + self.host

    def test_toc_jump_into_details_opens_it(self):
        pg = self.pg
        pg.goto(self.base + "/docs/r?doc=" + urllib.parse.quote("tower/" + self.NAME))
        pg.wait_for_selector(".rbar .tocb:not([hidden])", timeout=8000)
        pg.click(".rbar .tocb")
        pg.locator(".sheet li", has_text="判据细则").click()
        pg.wait_for_timeout(600)
        self.assertTrue(pg.evaluate("document.querySelector('iframe.fr').contentDocument.querySelector('details').open"))

    def test_details_open_state_survives_live_reload(self):
        pg = self.pg
        n = {"v": 0}

        def probe(r):
            n["v"] += 1
            r.fulfill(json={"m": "1" if n["v"] == 1 else "2", "latest": "/f/tower/x"})  # 第二次起文件「变了」
        pg.route("**/v/**", probe)
        pg.goto(self.base + "/f/tower/" + urllib.parse.quote(self.NAME) + "?embed=1")
        pg.wait_for_timeout(500)
        with pg.expect_event("load", timeout=10000):  # 第二次探针 m 变了 -> 脚本 reload
            pg.evaluate("document.querySelector('details').open=true")
        pg.wait_for_timeout(300)
        self.assertTrue(pg.evaluate("document.querySelector('details').open"))


if __name__ == "__main__":
    unittest.main()
