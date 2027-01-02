"""tg_turn.py 的单测：transcript 解析成「本轮范围」+ TG 入站判据，纯文件 I/O，
不碰网络/subprocess。"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_turn.py"

_spec = importlib.util.spec_from_file_location("tower_plugins.telegram.tg_turn", SCRIPT)
tg_turn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tg_turn)


def _user(text):
    return json.dumps({"type": "user", "message": {"content": [{"type": "text", "text": text}]}})


def _assistant(text):
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


def _queued(prompt):
    return json.dumps({"type": "attachment", "attachment": {
        "type": "queued_command", "prompt": prompt,
        "origin": "{'kind': 'channel', 'server': 'plugin:telegram:telegram'}"}})


def _tool_use(name):
    return json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": {}}]}})


def _tool_result():
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}})


def _write(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    f.write("\n".join(lines))
    f.close()
    return f.name


class TestCurrentTurnIsTg(unittest.TestCase):
    def test_tg_prefix_in_last_turn_is_tg(self):
        path = _write([_assistant("上一轮回复"), _user("[TG #6] 咋样了")])
        self.assertTrue(tg_turn.current_turn_is_tg(path))

    def test_real_plugin_channel_tag_no_tg_prefix_is_tg(self):
        # 2026-09-15 实测 bug：General 群里发消息没有 [TG #N] 前缀（那是子话题路由才加
        # 的），只有插件注入的 channel 标签，source 真实值是 "plugin:telegram:telegram"
        # 不是裸 "telegram"——之前判据猜错格式，把这种入站误判成终端。
        path = _write([_assistant("上一轮回复"),
                        _user('<channel source="plugin:telegram:telegram" chat_id="-100" '
                              'message_id="613" user="1" user_id="1" '
                              'ts="2026-09-15T03:49:01.000Z">咋样了')])
        self.assertTrue(tg_turn.current_turn_is_tg(path))

    def test_real_plugin_channel_tag_with_image_path_is_tg(self):
        path = _write([_assistant("上一轮回复"),
                        _user('<channel source="plugin:telegram:telegram" chat_id="-100" '
                              'message_id="199" user="1" user_id="1" '
                              'ts="2026-09-13T03:34:30.000Z" '
                              'image_path="/x/inbox/1.jpg">图')])
        self.assertTrue(tg_turn.current_turn_is_tg(path))

    def test_non_telegram_channel_source_is_not_tg(self):
        # 判据要真的看 source 里含不含 telegram，不是见到 <channel 标签就无脑算数
        path = _write([_assistant("上一轮回复"),
                        _user('<channel source="plugin:slack:slack" chat_id="-100">你好')])
        self.assertFalse(tg_turn.current_turn_is_tg(path))

    def test_plain_terminal_text_is_not_tg(self):
        path = _write([_assistant("上一轮回复"), _user("帮我查下进度")])
        self.assertFalse(tg_turn.current_turn_is_tg(path))

    def test_tg_marker_earlier_in_turn_still_counts(self):
        # 本轮范围不止看最后一条：话题消息跟紧跟着排队的 SendMessage 同批时也要认出来
        path = _write([_assistant("上一轮回复"), _user("[TG #6] 咋样了"), _user("追问一句")])
        self.assertTrue(tg_turn.current_turn_is_tg(path))

    def test_tg_marker_in_previous_turn_does_not_leak_forward(self):
        path = _write([
            _user("[TG #6] 第一句"), _assistant("回了第一句"),
            _user("终端里追问"),
        ])
        self.assertFalse(tg_turn.current_turn_is_tg(path))

    def test_queued_tg_message_mid_tool_call_is_tg(self):
        # 2026-10-11 #6：语音前台在 voice_converse 工具执行中收到 TG 消息，transcript
        # 记成 attachment/queued_command 不是 type=user，旧判据看不见，把 reply 拦了。
        # 回复前它还会先写一段「你说/我答」文本，本轮起点不能被这段文本挡掉。
        path = _write([_user("开语音"), _tool_use("voice_converse"),
                        _queued('<channel source="plugin:telegram:telegram" chat_id="-100" '
                                'message_id="9" user="1" user_id="1">你好'),
                        _tool_result(), _assistant("你说：你好\n我答：在")])
        self.assertTrue(tg_turn.current_turn_is_tg(path))

    def test_queued_terminal_message_mid_tool_call_is_not_tg(self):
        path = _write([_user("开语音"), _tool_use("voice_converse"),
                        _queued("终端里插一句"), _tool_result()])
        self.assertFalse(tg_turn.current_turn_is_tg(path))

    def test_queued_tg_in_previous_turn_does_not_leak_forward(self):
        path = _write([_queued('<channel source="plugin:telegram:telegram">你好'),
                        _assistant("回了"), _user("终端里追问")])
        self.assertFalse(tg_turn.current_turn_is_tg(path))

    def test_missing_transcript_is_not_tg(self):
        self.assertFalse(tg_turn.current_turn_is_tg("/no/such/file.jsonl"))

    def test_empty_transcript_path_is_not_tg(self):
        self.assertFalse(tg_turn.current_turn_is_tg(None))
        self.assertFalse(tg_turn.current_turn_is_tg(""))


if __name__ == "__main__":
    unittest.main()
