"""微信只读模块单元测试（全 mock + 脱敏演示样本，绝不接触真实微信窗口或消息）。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tower_plugins.voice.talk import voice_dispatch
from tower_plugins.voice.talk.mac import act, screen, vision
from tower_plugins.wechat import cli, reader


def _hit(text, x, y, w=80, h=20, conf=0.98):
    return vision.Hit(text, x, y, w, h, conf)


class TestWeChatReader(unittest.TestCase):
    def test_split_window_hits_separates_sidebar_and_chat(self):
        hits = [
            _hit('图标', 30, 100, 20, 20),       # 左侧图标栏，应过滤
            _hit('搜索', 200, 40, 60, 20),        # UI 噪声，应过滤
            _hit('演示联系人A', 200, 120),
            _hit('10:30', 310, 122),
            _hit('下午见', 210, 150),
            _hit('演示群B', 620, 50),
            _hit('张三：收到文件了', 640, 180),
            _hit('好的，谢谢', 880, 230),
        ]
        sidebar, chat = reader.split_window_hits(hits, limit=10)
        self.assertEqual(sidebar, ['演示联系人A 10:30', '下午见'])
        self.assertEqual(chat, ['演示群B', '张三：收到文件了', '好的，谢谢'])

    def test_overview_uses_vision_ocr_and_keeps_log_clean(self):
        hits = [
            _hit('测试群甲', 220, 120),
            _hit('演示正文9988', 700, 200),
        ]
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / 'wechat.log'
            with mock.patch.dict(os.environ, {'TOWER_WECHAT_LOG': str(log_file)}), \
                 mock.patch.object(screen, 'badge', return_value='2'), \
                 mock.patch.object(screen, 'window', return_value=screen.Window(1, 2, '微信')), \
                 mock.patch.object(vision, 'read', return_value=hits):
                res = reader.overview(query='演示正文9988', limit=8, run_id='wx000001')
            self.assertTrue(res['ok'])
            self.assertEqual(res['source'], 'vision_ocr')
            self.assertEqual(res['unread_text'], '未读红点：2条')
            self.assertEqual(res['matched_lines'], ['演示正文9988'])
            spoken = reader.format_spoken(res)
            self.assertIn('微信未读红点：2条', spoken)
            self.assertIn('演示正文9988', spoken)
            logged = log_file.read_text(encoding='utf-8')
            self.assertIn('run=wx000001', logged)
            self.assertNotIn('测试群甲', logged)
            self.assertNotIn('演示正文9988', logged)

    def test_overview_falls_back_to_dock_badge_when_window_closed(self):
        with mock.patch.object(screen, 'badge', return_value='5'), \
             mock.patch.object(screen, 'window', side_effect=act.Failed('微信没开着窗口')):
            res = reader.overview()
        self.assertTrue(res['ok'])
        self.assertEqual(res['source'], 'dock_badge')
        self.assertEqual(res['unread_text'], '未读红点：5条')
        self.assertIn('微信没开着窗口', reader.format_spoken(res))

    def test_cli_json_status(self):
        fake = dict(ok=True, unread_badge='1', unread_text='未读红点：1条', window_open=True)
        buf = io.StringIO()
        with mock.patch.object(reader, 'status', return_value=fake), redirect_stdout(buf):
            code = cli.main(['--json', 'status'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue())['unread_badge'], '1')


class TestVoiceWeChatDispatch(unittest.TestCase):
    def test_locked_only_returns_dock_unread_and_skips_ocr(self):
        heard = {'expires': 999999.0, 'locked': True}
        with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
             mock.patch.object(voice_dispatch.pending, 'heard', return_value=heard), \
             mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
             mock.patch.object(reader, 'dock_unread', return_value=('4', '未读红点：4条')), \
             mock.patch.object(reader, 'overview') as ov_mock:
            res = voice_dispatch.read_wechat('')
        self.assertTrue(res['ok'])
        self.assertIn('微信未读红点：4条', res['words'])
        self.assertIn('锁屏不读消息正文', res['words'])
        ov_mock.assert_not_called()

    def test_unlocked_reads_wechat_and_sets_peek_guard(self):
        heard = {'expires': 654321.0, 'locked': False}
        fake = dict(ok=True, source='vision_ocr', unread_text='未读红点：1条', sidebar_lines=['测试群一'], chat_lines=['你好'], matched_lines=[], window_note='')
        with tempfile.TemporaryDirectory() as td:
            peek_path = Path(td) / '.peeked'
            with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
                 mock.patch.object(voice_dispatch.pending, 'heard', return_value=heard), \
                 mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
                 mock.patch.object(voice_dispatch, '_peek', return_value=peek_path), \
                 mock.patch.object(reader, 'overview', return_value=fake) as ov_mock:
                res = voice_dispatch.read_wechat('测试群一')
            self.assertTrue(res['ok'])
            ov_mock.assert_called_once_with(query='测试群一', limit=10)
            self.assertIn('微信未读红点：1条', res['words'])
            self.assertEqual(peek_path.read_text(encoding='utf-8'), '654321.0')

    def test_disabled_wechat_plugin_returns_closed_message(self):
        heard = {'expires': 654321.0, 'locked': False}
        from tower_app.features.web.core import mirror_features as features
        with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
             mock.patch.object(voice_dispatch.pending, 'heard', return_value=heard), \
             mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
             mock.patch.object(features, 'disabled', return_value=frozenset({'wechat'})):
            res = voice_dispatch.read_wechat('测试群一')
        self.assertFalse(res['ok'])
        self.assertIn('微信插件未开启', res['spoken'])


if __name__ == '__main__':
    unittest.main()
