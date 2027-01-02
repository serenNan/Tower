"""待办卡的「现状」「建议下一步」两行：文件字段读取（旧文件兼容）、只有现状也显示卡片、进行中显示 content 全文、转义。"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.live_progress.mirror_todo_tail as tail  # noqa: E402
import tower_app.features.web.chat.mirror_ui_todopanel as ui  # noqa: E402


class TestTailNotes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        p = patch.dict("os.environ", {"TOWER_TODOS_DIR": self.dir.name})
        p.start()
        self.addCleanup(p.stop)

    def write(self, **doc):
        Path(self.dir.name, "s1.json").write_text(json.dumps({"session": "s1", "updated": 10, **doc}, ensure_ascii=False), encoding="utf-8")

    def todo(self):
        return tail.card("s1", None)["todo"]

    def test_status_and_next_ride_along_with_items(self):
        self.write(todos=[{"content": "做 A", "status": "in_progress"}], status="A 做到一半", next="等你拍：合不合")
        t = self.todo()
        self.assertEqual((t["status"], t["next"]), ("A 做到一半", "等你拍：合不合"))
        self.assertEqual(t["cur"], "做 A")

    def test_old_file_has_no_notes_keys(self):
        self.write(todos=[{"content": "做 A", "status": "pending"}])
        t = self.todo()
        self.assertNotIn("status", t)
        self.assertNotIn("next", t)

    def test_status_only_still_shows_card_with_empty_list(self):
        self.write(todos=[], status="纯问答，没有多步活")
        t = self.todo()
        self.assertEqual(t["items"], [])
        self.assertEqual(t["status"], "纯问答，没有多步活")

    def test_nothing_at_all_hides_card(self):
        self.write(todos=[])
        self.assertIsNone(self.todo())

    def test_self_file_in_progress_cur_keeps_active_form(self):
        """默认 self（旧文件或 writer=self）的显示与 main 完全一致：进行中用 activeForm。"""
        for extra in ({}, {"writer": "self"}):
            self.write(todos=[{"content": "改顶栏图标并加动画", "status": "in_progress", "activeForm": "改图标"}], **extra)
            t = self.todo()
            self.assertEqual(t["cur"], "改图标")
            self.assertEqual(t["items"][0]["activeForm"], "改图标")

    def test_ds_file_in_progress_shows_full_content_even_if_active_form_present(self):
        self.write(todos=[{"content": "改顶栏图标并加动画", "status": "in_progress", "activeForm": "改图标"}], writer="ds", status="x")
        t = self.todo()
        self.assertEqual(t["cur"], "改顶栏图标并加动画")
        self.assertEqual(t["items"][0]["activeForm"], "")


class TestUiNotes(unittest.TestCase):
    PLAN = {"todo": {"items": [{"status": "in_progress", "text": "<b>做 A</b> 全文", "activeForm": "做"}], "done": 0, "total": 1,
                     "cur": "x", "status": "现状 <i>1</i>", "next": "下一步 & 2"}}

    def test_notes_rows_escaped_and_labelled(self):
        out = ui.notes(self.PLAN)
        self.assertIn('class="tpn-row tpn-s"', out)
        self.assertIn('class="tpn-row tpn-n"', out)
        self.assertIn("现状</span>", out)
        self.assertIn("下一步</span>", out)
        self.assertIn("现状 &lt;i&gt;1&lt;/i&gt;", out)
        self.assertIn("下一步 &amp; 2", out)
        self.assertNotIn("<i>", out)

    def test_only_present_rows_render(self):
        out = ui.notes({"todo": {"items": [], "status": "只有现状"}})
        self.assertIn("tpn-s", out)
        self.assertNotIn("tpn-n", out)
        self.assertEqual(ui.notes({"todo": {"items": []}}), "")
        self.assertEqual(ui.notes(None), "")

    def test_box_has_notes_container_and_ds_row_shows_full_content(self):
        box = ui.box({"todo": {**self.PLAN["todo"], "items": [{"status": "in_progress", "text": "<b>做 A</b> 全文", "activeForm": ""}]}})
        self.assertIn('id="tpn"', box)
        self.assertIn("&lt;b&gt;做 A&lt;/b&gt; 全文", box)  # ds 面板没有 activeForm：进行中行显示 content 全文

    def test_self_row_keeps_active_form_for_in_progress(self):
        row = ui.row({"status": "in_progress", "text": "改顶栏图标并加动画", "activeForm": "改图标"})
        self.assertIn(">改图标<", row)
        self.assertNotIn("改顶栏图标并加动画", row)
        self.assertIn('id="tpn" hidden', ui.box({"todo": {"items": [{"status": "pending", "text": "x"}], "done": 0, "total": 1}}))

    def test_two_rows_use_different_theme_colours_and_no_animation(self):
        css = ui.CSS
        self.assertIn(".tp .tpn-row.tpn-s .tpn-k{color:var(--acc)}", css)
        self.assertIn(".tp .tpn-row.tpn-n .tpn-k{color:var(--you)}", css)
        block = css[css.index("#tpn{display:flex"):css.index("照 Claude 桌面端")]
        self.assertNotIn("animation", block)
        self.assertNotIn("transition", block)

    def test_js_notes_render_in_node(self):
        js = ui.JS
        start = js.index("function tpEsc")
        fn = js[start: js.index("\n", start)] + "\n" + js[js.index("function tpNotes"): js.index("\n", js.index("return o}")) ]
        code = fn + '\nconsole.log(JSON.stringify([tpNotes({status:"a<b>",next:"n&"}),tpNotes({status:"只有"}),tpNotes({items:[]}),tpNotes(null)]))'
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertIn("a&lt;b&gt;", got[0])
        self.assertIn("n&amp;", got[0])
        self.assertIn("tpn-s", got[1])
        self.assertNotIn("tpn-n", got[1])
        self.assertEqual(got[2:], ["", ""])
        self.assertIn("if(nn)nn.hidden=true", js)  # 现状/下一步行已停用，始终隐藏


class TestNoGlobalClassClash(unittest.TestCase):
    """待办面板「现状/下一步」曾用 tn/tk/tx：.tn 是左侧导航（fixed 全高）、.tk 是全屏遮罩，撞名后页面变暗、两行飘走。"""
    GLOBAL = {"tn", "tk", "tx", "tns", "tnx"}
    PLAN = TestUiNotes.PLAN

    @staticmethod
    def classes(html_text):
        return {c for m in re.findall(r'class="([^"]*)"', html_text) for c in m.split()}

    def test_server_notes_use_private_classes(self):
        self.assertFalse(self.classes(ui.notes(self.PLAN)) & self.GLOBAL)

    def test_js_notes_use_private_classes(self):
        js = ui.JS
        start = js.index("function tpEsc")
        fn = js[start: js.index("\n", start)] + "\n" + js[js.index("function tpNotes"): js.index("\n", js.index("return o}"))]
        out = subprocess.run(["node", "-e", fn + '\nconsole.log(tpNotes({status:"a",next:"b"}))'], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(self.classes(out.stdout) & self.GLOBAL)

    def test_css_does_not_style_global_nav_or_overlay_classes(self):
        self.assertIsNone(re.search(r"\.(tn|tk|tns|tnx)(?![\w-])", ui.CSS))


if __name__ == "__main__":
    unittest.main()
