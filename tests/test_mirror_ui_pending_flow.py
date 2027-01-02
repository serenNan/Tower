"""待发列表接入发送链路与「在等你」按钮：提交合成、真实 awbtn 联动（假 DOM，不碰真实会话）。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests.test_mirror_ui_pending import NODE


@unittest.skipUnless(NODE, "需要 node")
class SubmitIntegrationTest(unittest.TestCase):
    """提交时用待发列表合成消息；复用 esc 测试的假 DOM（EXT_JS 真实提交链路，发送走桩）。"""

    def run_js(self, body):
        from tests.test_mirror_esc_ui_state import DOM
        from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
        from tower_app.features.web.chat.mirror_ui_esc import ESC_JS
        stub = ('var PD=[],pdSentArg=null;function pdPick(){return PD}function pdCount(){return PD.length}'
                'function pdCompose(xs,m){return xs.map(x=>x.t).concat(m.trim()?[m.trim()]:[]).join("|")}'
                'function pdSent(xs){pdSentArg=xs.length;PD=[]}\n')
        script = DOM + stub + EXT_JS + ESC_JS + "\nmounts[0]();mounts[1]();\n(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        r = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_submit_sends_composed_message_and_clears_pending_and_input(self):
        got = self.run_js('PD=[{t:"A"},{t:"B"}];type("主文字");form.requestSubmit();await flush();'
                          'console.log(JSON.stringify([calls[0].body.text,PD.length,pdSentArg,txt.value]))')
        self.assertEqual(got, ["A|B|主文字", 0, 2, ""])

    def test_submit_with_empty_input_but_pending_items_still_sends(self):
        got = self.run_js('PD=[{t:"A"}];type("");form.requestSubmit();await flush();console.log(JSON.stringify([calls.length,calls[0].body.text]))')
        self.assertEqual(got, [1, "A"])

    def test_submit_with_nothing_pending_and_empty_input_sends_nothing(self):
        got = self.run_js('type("");form.requestSubmit();await flush();console.log(JSON.stringify(calls.length))')
        self.assertEqual(got, 0)

    def test_submit_without_pending_keeps_old_behaviour(self):
        got = self.run_js('type("原样");form.requestSubmit();await flush();console.log(JSON.stringify([calls[0].body.text,pdSentArg]))')
        self.assertEqual(got, ["原样", None])

    def test_send_button_enabled_by_pending_items_even_with_empty_input(self):
        got = self.run_js('PD=[{t:"A"}];type("");var a=button.disabled;PD=[];type("");console.log(JSON.stringify([a,button.disabled]))')
        self.assertEqual(got, [False, True])


if __name__ == "__main__":
    unittest.main()
