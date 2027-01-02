"""会话列表右键设紧急程度：脚本装配进会话页、只在桌面鼠标右键弹、走已有 /ledger/tag、语法与未定义调用守卫。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat.mirror_sessions_ui import CSS, JS  # noqa: E402
from tower_app.features.web.home.mirror_ui_linetag import LT_CSS, LT_JS  # noqa: E402
from tests import jsguard  # noqa: E402


class TestLineTagMenu(unittest.TestCase):
    def test_live_tag_appends_to_bottom_right(self):
        self.assertIn("b.appendChild(i)", LT_JS)
        self.assertIn(".side a .row-bottom>.urgent,.side a .row-bottom>.later{order:4}", CSS)

    def test_wired_into_session_page(self):
        js = jsguard.scripts(JS)[0]
        self.assertIn("function ltOpen(", js)
        self.assertIn(".lt-menu{", CSS)
        self.assertLess(js.index("function clr()"), js.index("function ltOpen("))  # 在置顶长按脚本之后注入，共用同一闭包

    def test_posts_existing_endpoint_with_exact_four_fields_and_token(self):
        self.assertIn('fetch("/sessions/tag"', LT_JS)
        self.assertIn('id:a.dataset.id||"",pane:a.dataset.lpane||a.dataset.pid||"",created:a.dataset.created||"",tag:tag', LT_JS)
        self.assertIn('"X-Board-Token":tk', LT_JS)
        self.assertIn("side.dataset.tok", LT_JS)

    def test_only_desktop_mouse_and_keeps_touch_long_press(self):
        self.assertIn('.pr>a[data-pid]', LT_JS)
        self.assertIn('matchMedia("(hover:hover)")', LT_JS)
        self.assertIn('e.pointerType!=="mouse"', LT_JS)
        self.assertNotIn("touchstart", LT_JS)

    def test_three_choices_and_light_toast_not_alert(self):
        for label in ('urgent:"急"', 'normal:"普通"', 'later:"稍后"'):
            self.assertIn(label, LT_JS)
        self.assertNotIn("alert(", LT_JS)
        self.assertIn("lt-toast", LT_JS)
        self.assertIn(".lt-toast{", LT_CSS)

    def test_core_menu_supports_rename_and_group_via_sessions_meta(self):
        self.assertIn('fetch("/sessions/meta"', LT_JS)
        self.assertIn('data-act="rename"', LT_JS)
        self.assertIn('data-act="group"', LT_JS)
        self.assertIn('a.dataset.id?"":', LT_JS)  # 台账里的线不给换分组

    def test_rename_keeps_ledger_number_and_uses_page_dialog(self):
        import json
        import subprocess
        start = LT_JS.index("function ltRename(")
        code = LT_JS[start:LT_JS.index("function ltOpen(")] + """
const out=[];let ask,answer;const towerAsk=(t)=>{ask=t;return Promise.resolve(answer)},ltMeta=(a,p,ok)=>{out.push(p);ok()},ltToast=t=>out.push(t);
const row=(name,id)=>{const nm={textContent:name};return {dataset:{id},querySelector:()=>nm,nm}};
(async()=>{const tick=()=>new Promise(setImmediate);
let r=row('#7 旧名','7');answer=' 新名 ';ltRename(r);await tick();out.push(ask.input,r.nm.textContent);
answer='';ltRename(r);await tick();
answer=undefined;ltRename(r);await tick();
r=row('随手起的','');answer='';ltRename(r);await tick();out.push(ask.input);
console.log(JSON.stringify(out))})()"""
        got = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(json.loads(got.stdout or "null"), [{"name": "新名"}, "旧名", "#7 新名", "名字不能为空", {"name": ""}, "随手起的"], got.stderr)

    def test_no_undefined_calls_and_syntax(self):
        js = jsguard.scripts(JS)[0]
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n.startswith("lt")], [])
        for s in jsguard.scripts(JS):
            self.assertEqual(jsguard.check_syntax(s), "")


if __name__ == "__main__":
    unittest.main()
