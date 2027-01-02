"""mirror_mode 单测：从读屏底栏取权限模式（实测样本：tests/fixtures/claude_esc_restored_input.txt 底栏 `auto mode on (shift+tab to cycle)`，
bypass 的底栏同样格式）；GET /s/<pane>/mode；Shift+Tab 前端钩子。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_input_api as api  # noqa: E402
import tower_app.features.web.chat.mirror_mode as mm  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_plugins.ai_claude.mode as cm  # noqa: E402

FX = Path(__file__).parent / "fixtures"
AUTO = (FX / "claude_esc_restored_input.txt").read_text()


class TestParse(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(cm.mode(AUTO), {"mode": "auto mode on", "label": "自动模式"})
        self.assertEqual(cm.mode("x\n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n")["label"], "跳过授权")
        self.assertEqual(cm.mode("x\n  ⏵⏵ accept edits on (shift+tab to cycle)\n")["label"], "自动接受改动")
        self.assertEqual(cm.mode("x\n  ⏸ plan mode on (shift+tab to cycle)\n")["label"], "计划模式")

    def test_default_and_unreadable(self):
        self.assertEqual(cm.mode("❯\n  ? for shortcuts\n"), {"mode": "", "label": "默认"})
        self.assertIsNone(cm.mode(None))
        self.assertIsNone(cm.mode(""))

    def test_only_bottom_lines_count(self):
        s = "聊天里提到 ⏵⏵ plan mode on 这句话\n" + "\n".join(["a"] * 12) + "\n❯\n  ? for shortcuts\n"
        self.assertEqual(cm.mode(s)["mode"], "")

    def test_unknown_mode_keeps_raw_text(self):
        self.assertEqual(cm.mode("x\n  ⏵⏵ new fancy mode on (shift+tab to cycle)\n"), {"mode": "new fancy mode on", "label": "new fancy mode on"})


class TestApi(unittest.TestCase):
    def test_mode_route(self):
        with mock.patch.object(mm, "read_screen", return_value=AUTO):
            code, body, _ = api.get({"id": "w1:p1", "agent": "claude"}, "mode")
        self.assertEqual((code, json.loads(body)["label"]), (200, "自动模式"))
        with mock.patch.object(mm, "read_screen") as r:
            self.assertEqual(json.loads(api.get({"id": "w1:p1", "agent": "codex"}, "mode")[1]), {"mode": None, "label": None})
        r.assert_not_called()
        self.assertEqual(api.get(None, "mode")[0], 404)
        self.assertEqual(api.match("/s/w1%3Ap1/mode"), ("w1:p1", "mode"))
        self.assertIsNone(api.match("/s/w1%3Ap1/modes"))


class TestJs(unittest.TestCase):
    def test_hooks(self):
        for s in ('"/mode"', '"shift+tab"', "/key", "e.shiftKey", "mdl"):
            self.assertIn(s, ui.JS, s)

    def test_last_mode_shows_at_once_when_switching_back(self):
        from tower_app.features.web.chat.mirror_ui_mode import MODE_JS
        code = """var P='a',mounts=[],f={dataset:{}},t={addEventListener(){}},wait=[],bar=[];
var keepK=()=>P+'|s',inGet=()=>new Promise(ok=>wait.push(ok)),$=()=>({appendChild(x){bar.push(x)}}),document={createElement:()=>({})};
""" + MODE_JS + """
(async()=>{const out=[],go=async(p,label)=>{P=p;mounts.forEach(x=>x());out.push(mdB.hidden?null:mdB.textContent);wait.pop()({label});await 0;await 0};
await go('a','甲');await go('b','乙');await go('a',null);await go('a','甲');console.log(JSON.stringify(out))})()"""
        import subprocess
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [None, None, "⇧⇥ 甲", None])   # 别的会话的模式不串；读不到就不再留着


if __name__ == "__main__":
    unittest.main()
