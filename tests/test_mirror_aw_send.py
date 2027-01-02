"""拍板和输入框共用发送队列，草稿、附件和 Esc 跟踪保持原行为。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_esc_ui_state import DOM
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS


@unittest.skipUnless(shutil.which("node"), "没有 node")
class DecisionSendTest(unittest.TestCase):
    def run_js(self, body):
        script = DOM + 'var inH={},inHi=-1;\n' + EXT_JS + ESC_JS + '\nmounts.forEach(function(f){f()});\n'
        script += '(async function(){' + body + '})().catch(e=>{console.error(e);process.exit(1)});'
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_decision_keeps_draft_and_attachments_and_uses_undo_tracking(self):
        got = self.run_js('type("未发草稿");atts=[{name:"未发附件"}];var result=sendText("1 做",[]);'
                          'await flush();send.resolve(response(true,"ok"));var ok=await result;'
                          'console.log(JSON.stringify([ok,txt.value,atts.length,calls[0],esLast.t,bubbles.length]));')
        self.assertEqual(got, [True, "未发草稿", 1, {"url": "/s/pane/send", "body": {"text": "1 做"}}, "1 做", 1])

    def test_failed_decision_returns_false(self):
        got = self.run_js('var result=sendText("2 不做",[]);await flush();send.resolve(response(false,"拒绝"));'
                          'console.log(JSON.stringify([await result,bubbles.length,txt.value]));')
        self.assertEqual(got, [False, 0, "2 不做"])  # 明确没发出去：气泡撤掉，原文放回输入框（见 scOutcome）

    def test_busy_send_does_not_create_an_optimistic_bubble(self):
        got = self.run_js('esBusy=true;var ok=await sendText("1 做",[]);console.log(JSON.stringify([ok,calls.length,bubbles.length]));')
        self.assertEqual(got, [False, 0, 0])

    def test_empty_composer_can_undo_decision_through_existing_path(self):
        # Esc 不再撤回（单 Esc 一律打断），撤回走气泡按钮 = esUndo
        got = self.run_js('var result=sendText("1 做",[]);await flush();send.resolve(response(true,"ok"));await result;'
                          'esUndo();await flush();console.log(JSON.stringify([txt.value,calls.at(-1)]));')
        self.assertEqual(got, ["1 做", {"url": "/s/pane/undo", "body": {"text": "1 做"}}])

    def test_quick_send_invalidates_composer_history(self):
        got = self.run_js('inH={pane:["旧消息"]};inHi=2;sendText("1 做",[]);'
                          'console.log(JSON.stringify([inH.pane===undefined,inHi]));')
        self.assertEqual(got, [True, -1])
