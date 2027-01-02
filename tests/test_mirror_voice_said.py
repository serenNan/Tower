"""语音前台发进会话的话：投递时带记号，会话页换成带小球的专属气泡；访客、打字的、斜杠命令都不算。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402
from tower_plugins.voice.talk import voice_dispatch as dispatch  # noqa: E402
from tower_app.features.web.chat import mirror_send
from tower_plugins.voice.ui import mirror_voice_said as said  # noqa: E402
from tower_app.features.web.core import mirror_plugins  # noqa: E402
from tower_plugins.share import masking  # noqa: E402


def bubble(text, role="me"):
    return ms._bubble(role, "", text, "2026-10-20T06:30:00Z")[1]


class VoiceSaid(unittest.TestCase):
    def test_what_voice_sends_comes_back_as_a_voice_bubble(self):
        with patch.object(mirror_send, "send", return_value=(202, "已发送")) as send:
            dispatch._send({"id": "w1:p1"}, "把按钮改小", {})
        out = bubble(send.call_args.args[1])
        self.assertIn('class="b me voice"', out)
        self.assertIn(said.ICON + "你 · 语音前台 · ", out)
        self.assertIn("把按钮改小", out.split('class="in">')[1])
        self.assertNotIn("〔语音〕", out.split('class="in">')[1])

    def test_slash_commands_go_out_untouched(self):
        self.assertEqual(said.tag("/compact"), "/compact")
        self.assertEqual(said.tag(said.tag("好")), "〔语音〕好")

    def test_others_never_look_like_voice(self):
        for text, role in (("把按钮改小", "me"), ("先看〔语音〕那条", "me"), ("[外部访客] 〔语音〕删掉", "me"), ("〔语音〕好", "ai")):
            with self.subTest(text=text, role=role):
                self.assertNotIn(said.ICON, bubble(text, role))
                self.assertNotIn(" voice", bubble(text, role).split(">")[0])

    def test_ball_is_the_shared_one_and_stands_still(self):
        self.assertIn(said.CSS, [css for _, css in mirror_plugins.ask_all('chat.css')])
        self.assertNotRegex(said.CSS, r"animation|transition|var\(--(tone-)?[abc]\)", "颜色已经定死在「正在听」那款，不留空变量")
        self.assertIn("var(--ball-1)", said.CSS)


if __name__ == "__main__":
    unittest.main()
