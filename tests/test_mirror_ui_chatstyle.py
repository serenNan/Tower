"""设置里的「对话样式」：整行（默认）/ 气泡靠右；按设备存 localStorage，只在 <html data-chat-style="bubble"> 时改样子，分享页的访客也能选。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_settings as settings
import tower_app.features.web.core.mirror_ui_chatstyle as ui
from tower_app.features.web.chat import mirror_sessions_ui
from tower_plugins.share import theme_ui


def run_node(stored, steps="", frame="null"):
    """桩掉浏览器跑 JS，执行 steps 后返回 [html 上的标记, 存下来的值, 两个按钮的按下状态]。"""
    code = """
const store=%s,on={},root={dataset:{}};global.window=global;window.frameElement=%s;
const btns=['row','bubble'].map(v=>({dataset:{chatStyleSet:v},setAttribute(k,x){this.on=x},closest(){return this}}));
global.localStorage={getItem:k=>{if(store.boom)throw 1;return store[k]??null},setItem(k,v){if(store.boom)throw 1;store[k]=v}};
global.addEventListener=(n,f)=>on['w:'+n]=f;
global.document={documentElement:root,querySelectorAll:()=>btns,addEventListener:(n,f)=>on[n]=f};
%s
const click=i=>on.click({target:btns[i]});%s
console.log(JSON.stringify([root.dataset.chatStyle??null,store['tn-chat-style']??null,btns.map(b=>b.on)]))""" % (json.dumps(stored), frame, ui.JS, steps)
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


class PanelTest(unittest.TestCase):
    def test_in_owner_settings_and_guest_theme_panel(self):
        for panel in (settings.PANEL, theme_ui.PANEL):
            self.assertIn("<h4>对话样式</h4>", panel)
            for value, label in (("row", "整行"), ("bubble", "气泡靠右")):
                self.assertRegex(panel, f'data-chat-style-set="{value}"[^>]*>{label}<')
        for css in (settings.CSS, theme_ui.CSS):
            self.assertIn(ui.PANEL_CSS, css)

    def test_applied_before_first_paint_on_both_pages(self):
        out = settings.inject("<html><head><style>body{color:red}</style></head></html>")
        self.assertLess(out.index('id="mirror-chat-style"'), out.index("<style>body"))
        self.assertIn(ui.HEAD, theme_ui.HEAD)

    def test_css_only_hits_when_chosen(self):
        self.assertIn(ui.CSS, mirror_sessions_ui.CSS)
        for line in ui.CSS.splitlines():
            self.assertTrue(line.startswith('html[data-chat-style="bubble"]:not(#_s):not(#_t):not(#_u) body .chat>'), line)
            self.assertNotIn(",html", line)

    def test_withdrawn_question_stays_hidden(self):
        """撤回的提问靠 .rwcut{display:none!important} 藏着，气泡的 display 不能把它顶出来。"""
        self.assertIn(".rwcut{display:none!important}", mirror_sessions_ui.CSS)
        shown = [line for line in ui.CSS.splitlines() if "display:" in line]
        self.assertTrue(shown)
        for line in shown:
            self.assertIn(":not(.rwcut)", line.split("{")[0])

    def test_qhi_highlight_unclips_bubble_shadow(self):
        """跳转高亮期间解除外层 .b.me 的 content-visibility:auto 裁剪，让圆角发光不被切成尖角。"""
        self.assertIn(".b.me.qhi{animation:none;content-visibility:visible!important}", ui.CSS)
        self.assertIn(".b.me.qhi>.in{animation:qhi 1.5s ease-out}", ui.CSS)


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class SwitchTest(unittest.TestCase):
    def test_default_and_bad_value_keep_row(self):
        self.assertEqual(run_node({}), [None, None, ["true", "false"]])
        self.assertEqual(run_node({"tn-chat-style": "x"})[0], None)

    def test_choice_applies_at_once_is_saved_and_can_go_back(self):
        self.assertEqual(run_node({}, "click(1)"), ["bubble", "bubble", ["false", "true"]])
        self.assertEqual(run_node({"tn-chat-style": "bubble"})[0], "bubble")
        self.assertEqual(run_node({"tn-chat-style": "bubble"}, "click(0)"), [None, "row", ["true", "false"]])

    def test_other_tab_change_follows(self):
        self.assertEqual(run_node({}, "on['w:storage']({key:'tn-chat-style',newValue:'bubble'})")[0], "bubble")

    def test_storage_blocked_still_switches(self):
        self.assertEqual(run_node({"boom": 1}, "click(1)")[0], "bubble")

    def test_embedded_steward_and_writer_chats_keep_their_own_bubble(self):
        for frame in ("{id:'st-chat-frame',closest:()=>null}", "{id:'',closest:()=>({})}", "{id:'',stTopic:{key:'bill'},closest:()=>null}"):
            self.assertEqual(run_node({"tn-chat-style": "bubble"}, frame=frame)[0], None)
        self.assertEqual(run_node({"tn-chat-style": "bubble"}, frame="{id:'',closest:()=>null}")[0], "bubble")


if __name__ == "__main__":
    unittest.main()
