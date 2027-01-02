"""测试聊天气泡内嵌交互卡片（mirror_widget + mirror_ui_widget）。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "central-hub" / "scripts"
for p in (str(ROOT), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from tower_app.features.web.chat import mirror_md, mirror_ui_widget, mirror_widget


class MirrorWidgetTest(unittest.TestCase):
    def test_fenced_widget_renders_sandboxed_card_without_same_origin(self):
        md = (
            "先看对比：\n"
            "```tower-widget 方案对比 Demo\n"
            "<button onclick=\"sendPrompt('选 A')\">选 A</button>\n"
            "```\n"
        )
        out = mirror_md.render(md, chat=True, widgets=True)
        self.assertIn('class="twg"', out)
        self.assertIn('data-title="方案对比 Demo"', out)
        self.assertIn('sandbox="allow-scripts"', out)
        self.assertNotIn("allow-same-origin", out)
        self.assertNotIn("srcdoc=", out)
        self.assertIn('src="/_a/w/', out)
        import re
        m = re.search(r'src="/_a/w/([0-9a-f]{12})\.html"', out)
        self.assertIsNotNone(m)
        cached = mirror_widget.get_cached(m.group(1))
        self.assertIsNotNone(cached)
        self.assertIn("sendPrompt", cached)
        self.assertIn("twg-prompt", cached)
        self.assertIn("twg-size", cached)
        self.assertIn("input[type=password]", cached)

    def test_reply_serves_sandboxed_widget_and_rejects_bad_path(self):
        out = mirror_widget.render_card("<div>hi</div>", "测试卡")
        import re
        wid = re.search(r'data-wid="([0-9a-f]{12})"', out).group(1)
        got = {}

        class FakeHandler:
            def reply(self, code, body, ctype="text/html", extra=None, csp=None, **kw):
                got.update(code=code, body=body, ctype=ctype, extra=extra, csp=csp, kw=kw)

        mirror_widget.reply(FakeHandler(), f"/_a/w/{wid}.html")
        self.assertEqual(got["code"], 200)
        self.assertIn("sandbox allow-scripts", got["csp"])
        self.assertNotIn("allow-same-origin", got["csp"])
        self.assertIn("frame-ancestors 'self'", got["csp"])
        self.assertIn("<div>hi</div>", got["body"])
        self.assertIs(got["kw"].get("inject_ui"), False)

        got.clear()
        mirror_widget.reply(FakeHandler(), "/_a/w/../../etc/passwd")
        self.assertEqual(got["code"], 404)

    def test_long_fenced_widget_not_truncated_by_bubble_cut(self):
        """超过 CUT 字数的 AI 回复若含 tower-widget，不应把代码块腰斩成摘要导致脚本 SyntaxError。"""
        import re
        import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles

        pad = "/* " + ("a" * (mirror_bubbles.CUT + 500)) + " */"
        md = (
            "```tower-widget\n"
            "<!-- title: 长对比卡 -->\n"
            "<div id=\"box\"></div>\n"
            f"<script>{pad}\nwindow.__done=1;</script>\n"
            "```\n\n"
            "AWAITING:\n1. 你拍 选哪个：A/B"
        )
        _, ai_html = mirror_bubbles._bubble("ai", "", md)
        self.assertIn('class="twg"', ai_html)
        self.assertIn('data-title="长对比卡"', ai_html)
        m = re.search(r'src="/_a/w/([0-9a-f]{12})\.html"', ai_html)
        self.assertIsNotNone(m)
        cached = mirror_widget.get_cached(m.group(1))
        self.assertIn("window.__done=1;", cached)
        self.assertNotIn("摘要，可查看完整内容", cached)

    def test_widget_disabled_for_user_or_guest_messages(self):
        import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles

        md = "```tower-widget 诱饵\n<button onclick=\"sendPrompt('rm')\">点我</button>\n```"
        self.assertNotIn('class="twg"', mirror_md.render(md, chat=True))
        _, ai_html = mirror_bubbles._bubble("ai", "", md)
        _, me_html = mirror_bubbles._bubble("me", "", md)
        self.assertIn('class="twg"', ai_html)
        self.assertNotIn('class="twg"', me_html)

    def test_title_comment_fallback_and_escape(self):
        out = mirror_widget.render_card('<!-- title: 报价<script> --><div>ok</div>')
        self.assertIn('data-title="报价&lt;script&gt;"', out)
        self.assertNotIn("报价<script>", out)

    def test_empty_or_oversized_widget_returns_empty(self):
        self.assertEqual(mirror_widget.render_card("   "), "")
        self.assertEqual(mirror_widget.render_card("a" * (mirror_widget.MAX_BYTES + 1)), "")

    def test_file_cards_loads_local_widget_and_blocks_escape_and_symlink(self):
        with tempfile.TemporaryDirectory() as td:
            wdir = Path(td) / "widgets"
            wdir.mkdir()
            good = wdir / "plan-cmp.html"
            good.write_text("<div>hello widget</div>", encoding="utf-8")
            secret = Path(td) / "secret.html"
            secret.write_text("<div>secret</div>", encoding="utf-8")
            sym = wdir / "link.html"
            sym.symlink_to(secret)

            with mock.patch.dict(os.environ, {"TOWER_WIDGETS_DIR": str(wdir)}):
                html_in = f"<p>{good}</p><p>{wdir}/../secret.html</p><p>{sym}</p>"
                out = mirror_widget.file_cards(html_in)
                self.assertEqual(out.count('class="twg"'), 1)
                self.assertIn('data-title="plan-cmp"', out)
                self.assertNotIn("secret&lt;/div&gt;", out)

    def test_other_fenced_blocks_unchanged(self):
        out = mirror_md.render("```diff\n-old\n+new\n```", chat=True)
        self.assertIn('class="df"', out)
        self.assertNotIn('class="twg"', out)

    def test_file_cards_skips_html_attrs_and_blocks_oversized_file(self):
        with tempfile.TemporaryDirectory() as td:
            wdir = Path(td) / "widgets"
            wdir.mkdir()
            good = wdir / "ok.html"
            good.write_text("<div>ok</div>", encoding="utf-8")
            big = wdir / "big.html"
            big.write_text("x" * (mirror_widget.MAX_BYTES + 10), encoding="utf-8")
            with mock.patch.dict(os.environ, {"TOWER_WIDGETS_DIR": str(wdir)}):
                # 属性内部路径不误触发，超大文件被拒
                html_in = f'<iframe srcdoc="{good}"></iframe><p>{big}</p>'
                out = mirror_widget.file_cards(html_in)
                self.assertEqual(out, html_in)

    def test_card_height_is_reserved_when_shown_again(self):
        from tower_app.features.web.chat import mirror_ui_widget as w
        self.assertIn("fr.style.height=TWGH[d.wid]=", w.WIDGET_JS)
        i = w.WIDGET_JS.index("var TWGH={}")
        code = """var mounts=[],fr={style:{}},other={style:{}},card=(id,x)=>({dataset:{wid:id},querySelector:()=>x});
var document={querySelectorAll:()=>[card('aaa',fr),card('bbb',other)]};""" + w.WIDGET_JS[i:w.WIDGET_JS.index("function twgSyncAll")] + """
TWGH.aaa='420px';mounts.forEach(f=>f());console.log(JSON.stringify([fr.style.height,other.style.height||null]))"""
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["420px", None])

    def test_ui_assets_registered_and_guard_present(self):
        from tower_app.features.web.chat import mirror_sessions_ui

        self.assertIn(".twg{", mirror_sessions_ui.CSS)
        self.assertIn("twg-prompt", mirror_sessions_ui.JS)
        self.assertIn("twg-ov", mirror_ui_widget.WIDGET_CSS)
        self.assertIn("--acc-fg", mirror_ui_widget.WIDGET_JS)
        self.assertIn("e.stopPropagation()", mirror_ui_widget.WIDGET_JS)
        self.assertNotIn('type:"twg-theme",wid:', mirror_ui_widget.WIDGET_JS)


if __name__ == "__main__":
    unittest.main()
