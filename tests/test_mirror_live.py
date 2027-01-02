"""mirror_live 单测：/v 探针与 /f/ html 注入（复用 test_mirror_server 的真起 127.0.0.1 随机端口夹具）。"""
import json
import os
import re
import unittest
from pathlib import Path

from tests.test_mirror_server import Base


class TestProbe(Base):
    def v(self, p, **kw):
        code, body, r = self.req("GET", p, **kw)
        return code, (json.loads(body) if code == 200 else body), r

    def test_m_and_latest(self):
        code, d, r = self.v("/v/tower/%238%20y.html")
        self.assertEqual(code, 200)
        self.assertEqual(d["latest"], "/f/tower/%238%20y.html")
        self.assertEqual(r.getheader("Content-Type"), "application/json")
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        f = self.tmp / "tower" / "#8 y.html"
        os.utime(f, (5000, 5000))
        self.assertNotEqual(self.v("/v/tower/%238%20y.html")[1]["m"], d["m"])

    def test_old_version_points_to_newer(self):
        self.assertEqual(self.v("/v/tower/%238%20x.html")[1]["latest"], "/f/tower/%238%20y.html")
        (self.tmp / "tower" / "#80 z.html").write_text("z")  # 编号 80 不混进 8
        self.assertEqual(self.v("/v/tower/%238%20x.html")[1]["latest"], "/f/tower/%238%20y.html")

    def test_self_latest(self):
        (self.tmp / "tower" / "plain.html").write_text("p")
        self.assertEqual(self.v("/v/tower/plain.html")[1]["latest"], "/f/tower/plain.html")
        (self.tmp / "kehu" / "#8 a.html").write_text("a")
        (self.tmp / "kehu" / "#8 b.html").write_text("b")
        os.utime(self.tmp / "kehu" / "#8 a.html", (1000, 1000))
        self.assertEqual(self.v("/v/kehu/%238%20a.html")[1]["latest"], "/f/kehu/%238%20a.html")

    def test_errors(self):
        for p in ("/v/tower/../x", "/v/tower/link.html", "/v/nope/a.png", "/v/tower/nofile.html"):
            self.assertEqual(self.req("GET", p)[0], 404, p)


class TestInject(Base):
    def test_html_injected(self):
        f = self.tmp / "tower" / "#8 y.html"
        f.write_text("<html><body><p>new</p></body></html>")
        code, body, r = self.req("GET", "/f/tower/%238%20y.html")
        self.assertIn("setInterval", body)
        self.assertLess(body.index("setInterval"), body.index("</body>"))
        self.assertIn("connect-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(f.read_text(), "<html><body><p>new</p></body></html>")

    def test_no_body_tag_appends(self):
        body = self.req("GET", "/f/tower/%238%20y.html")[1]
        self.assertTrue(body.startswith("<p>new</p><script>"))
        self.assertEqual((self.tmp / "tower" / "#8 y.html").read_text(), "<p>new</p>")

    def test_png_and_docs_untouched(self):
        code, body, r = self.req("GET", "/f/tower/a.png")
        self.assertNotIn("setInterval", body)
        self.assertIn("connect-src 'none'", r.getheader("Content-Security-Policy"))
        self.assertIn("connect-src 'none'", self.req("GET", "/f/tower/a.png")[2].getheader("Content-Security-Policy"))


class EmbedZoomTest(unittest.TestCase):
    """点图放大：讲解页用全站共用的看大图，旧模板页用自带的；.zoom 图不被压扁。"""

    def test_embed_uses_the_shared_viewer_for_every_picture(self):
        import tower_app.features.web.core.mirror_ui_viewer as viewer
        import tower_plugins.docs.mirror_live as live
        out = live.inject(b"<html><head></head><body><img src=a.png></body></html>", None, True).decode()
        self.assertEqual(out.count(viewer.DOC_HEAD), 1)
        self.assertLess(out.index(viewer.DOC_HEAD), out.index("</head>"))
        self.assertNotIn(viewer.JS, live.inject(b"<html><head></head><body>x</body></html>").decode())  # 直开不注入

    def test_old_template_page_keeps_its_own_zoom_only(self):
        """按旧 html 模板写的页自带一份放大脚本：再装一套会点一下弹两层。"""
        import tower_app.features.web.core.mirror_ui_viewer as viewer
        import tower_plugins.docs.mirror_live as live
        tpl = (Path(__file__).resolve().parents[1] / "skills/explainer-page/assets/template.html").read_bytes()
        out = live.inject(tpl, None, True).decode()
        self.assertNotIn(viewer.JS, out)
        self.assertIn(live.OWN_ZOOM_CSS, out)  # 有的旧页只有脚本没有遮罩样式

    def test_embed_zoom_img_not_squashed(self):
        import tower_plugins.docs.mirror_live as live
        self.assertIn(".zoom img{max-width:none!important", live.EMBED_CSS)
        self.assertIn("th,td{min-width:7em", live.EMBED_CSS)  # 旧页窄表列不再被压成竖条

    def test_embed_table_fade_uses_page_bg(self):
        """表格横滚遮罩起点要用页面底色 --bg，不能用系统色 Canvas。
        Canvas 跟 color-scheme 走：深色讲解页没声明 color-scheme 时被解析成白色，#0d1117 底上盖一层白雾，
        首列文字整个发白（#E 8090 客户账号表就是这现象）。--bg 与页面底色一致，旧页没有才回落 Canvas。"""
        import tower_plugins.docs.mirror_live as live
        fade = [line for line in live.EMBED_CSS.split("\n") if "linear-gradient" in line]
        self.assertTrue(fade, "EMBED_CSS 里找不到表格遮罩")
        for line in fade:
            self.assertEqual(line.count("var(--bg,Canvas) 30%"), 2, "左右两道遮罩都得用 --bg")  # 左/右各一处
            self.assertNotIn("Canvas", line.replace("var(--bg,Canvas)", ""), "还有裸 Canvas 色标")

    def test_template_table_scrolls_on_phone(self):
        root = Path(__file__).resolve().parents[1] / "skills/explainer-page/assets/template.html"
        tpl = root.read_text(encoding="utf-8")
        self.assertIn("@media(max-width:600px){table{display:block;overflow-x:auto", tpl)
        self.assertIn("th,td{border:1px solid var(--line)", tpl)
        self.assertIn("min-width:7em;overflow-wrap:anywhere}}", tpl)  # 手机宽列不再被压成竖条  # 手机宽列不被压成竖条，超出容器才横滑


if __name__ == "__main__":
    unittest.main()


class InjectChatTest(unittest.TestCase):
    def test_chat_button(self):
        import tower_plugins.docs.mirror_live as live
        out = live.inject(b"<body>x</body>", '/s/w1%3Ap5"><script>').decode()
        self.assertIn('href="/s/w1%3Ap5&quot;&gt;&lt;script&gt;"', out)  # 转义，跳不出 href
        self.assertIn("对话 ›", out)
        self.assertNotIn("对话 ›", live.inject(b"<body>x</body>").decode())

    def test_embed_follows_font_setting(self):
        import tower_plugins.docs.mirror_live as live
        page = b"<html><head></head><body>x</body></html>"
        out = live.inject(page, None, True).decode()
        self.assertIn('localStorage.getItem("tn-ui")', out)  # 嵌入页读设置倍率设 zoom，storage 事件实时跟
        self.assertIn("style.zoom", out)
        self.assertIn('e.key==="tn-ui"', out)
        self.assertLess(out.index("style.zoom"), out.index("</head>"))
        self.assertNotIn("style.zoom", live.inject(page).decode())  # 直接打开不动
        self.assertIn('"DOMContentLoaded"', out)  # 不等图片 load 就放大
        self.assertIn("createTreeWalker", out)  # 按正文文字字数加权，不挑 p/td 标签

    def test_embed_is_not_forced_to_screen_height(self):
        """嵌入页靠放大整页调字号，再要求它至少一屏高，短文下面就多出一截空白滚动；直接打开的照常。"""
        import tower_plugins.docs.mirror_live as live
        page = b"<html><head></head><body>x</body></html>"
        self.assertNotIn("min-height:100vh", live.inject(page, embed=True).decode())
        self.assertIn("html{min-height:100vh}", live.inject(page).decode())

    def test_embed_mobile_css(self):
        import tower_plugins.docs.mirror_live as live
        out = live.inject(b"<html><head><title>t</title></head><body>x</body></html>", None, True).decode()
        self.assertIn("@media (max-width:899px){html,body{max-width:100%", out)
        self.assertLess(out.index("max-width:899px"), out.index("</head>"))
        self.assertEqual(out.lower().count('name="viewport"'), 1)
        self.assertEqual(live.inject(b"<head><meta name=viewport content=x></head>", None, True).decode().lower().count("viewport"), 1 + live.inject(b"<head></head>").decode().lower().count("viewport"))
        self.assertNotIn("max-width:899px", live.inject(b"<head></head><body>x</body>").decode())  # 直接打开不注入
