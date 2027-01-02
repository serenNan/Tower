"""飞书只读查询模块单元测试（全 mock + 脱敏演示样本，不接触真实飞书账号或窗口）。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tower_plugins.feishu_chat import cli, cli_client, desktop_reader, service
from tower_plugins.voice.talk import voice_dispatch


def _proc(stdout='', stderr='', returncode=0):
    return mock.Mock(stdout=stdout, stderr=stderr, returncode=returncode)


class TestFeishuCliClient(unittest.TestCase):
    def test_blocks_non_readonly_commands(self):
        for forbidden in (
            ('im', '+messages-send'),
            ('im', '+messages-reply'),
            ('im', '+chat-create'),
            ('im', 'messages', 'delete'),
            ('api', 'POST', '/open-apis/im/v1/messages'),
        ):
            with self.assertRaises(cli_client.FeishuError):
                cli_client.run_readonly(forbidden)

    def test_auth_status_user_missing_and_log_hygiene(self):
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / 'feishu.log'
            payload = {
                'brand': 'feishu',
                'identities': {
                    'bot': {'status': 'ready', 'available': True},
                    'user': {'status': 'missing', 'available': False, 'userName': '演示用户甲'},
                },
            }
            with mock.patch.dict(os.environ, {'TOWER_FEISHU_LOG': str(log_file), 'TOWER_LARK_CLI': 'lark-cli'}), \
                 mock.patch('subprocess.run', return_value=_proc(stdout=json.dumps(payload))):
                st = cli_client.auth_status(run_id='test0001')
            self.assertTrue(st['installed'])
            self.assertFalse(st['user_ready'])
            self.assertTrue(st['bot_ready'])
            self.assertIn('auth login', st['auth_hint'])
            logged = log_file.read_text(encoding='utf-8')
            self.assertIn('run=test0001', logged)
            self.assertNotIn('演示用户甲', logged)

    def test_list_and_search_messages_redact_logs(self):
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / 'feishu.log'
            payload = {
                'ok': True,
                'identity': 'user',
                'data': {
                    'messages': [
                        {'message_id': 'om_demo_1', 'sender': {'name': '测试人乙'}, 'content': '{"text":"机密演示正文123"}'}
                    ]
                },
            }
            with mock.patch.dict(os.environ, {'TOWER_FEISHU_LOG': str(log_file), 'TOWER_LARK_CLI': 'lark-cli'}), \
                 mock.patch('subprocess.run', return_value=_proc(stdout=json.dumps(payload))) as run_mock:
                msgs = cli_client.search_messages('机密演示关键词', limit=5, run_id='test0002')
            self.assertEqual(len(msgs), 1)
            cmd = run_mock.call_args.args[0]
            self.assertEqual(cmd[:3], ['lark-cli', 'im', '+messages-search'])
            logged = log_file.read_text(encoding='utf-8')
            self.assertNotIn('机密演示关键词', logged)
            self.assertNotIn('机密演示正文123', logged)
            self.assertNotIn('测试人乙', logged)


class TestFeishuService(unittest.TestCase):
    def test_overview_prefers_lark_cli_when_user_ready(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        chats = [{'chat_id': 'oc_demo_1', 'name': '项目联调群', 'chat_type': 'group'}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(desktop_reader, 'dock_unread', return_value=('2', '未读红点：2条')), \
             mock.patch.object(cli_client, 'list_chats', return_value=chats):
            res = service.overview(limit=5)
        self.assertTrue(res['ok'])
        self.assertEqual(res['source'], 'lark_cli')
        self.assertEqual(res['chats'][0]['name'], '项目联调群')
        spoken = service.format_spoken(res)
        self.assertIn('未读红点：2条', spoken)
        self.assertIn('项目联调群', spoken)

    def test_overview_falls_back_to_desktop_when_user_not_logged_in(self):
        auth = dict(installed=True, user_ready=False, bot_ready=True, auth_hint=cli_client.AUTH_HINT)
        win = dict(ok=True, lines=['测试群A', '演示消息：下午三点开会'], truncated=False)
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(desktop_reader, 'dock_unread', return_value=('1', '未读红点：1条')), \
             mock.patch.object(desktop_reader, 'read_window_texts', return_value=win):
            res = service.overview(limit=5)
        self.assertTrue(res['ok'])
        self.assertEqual(res['source'], 'desktop_fallback')
        self.assertEqual(res['lines'], ['测试群A', '演示消息：下午三点开会'])
        spoken = service.format_spoken(res)
        self.assertIn('未读红点：1条', spoken)
        self.assertIn('桌面可见内容', spoken)

    def test_chat_messages_resolves_name_and_formats_text(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        hits = [{'chat_id': 'oc_demo_9', 'name': '测试群B'}]
        msgs = [{'message_id': 'om_1', 'sender': {'name': '张三'}, 'content': '{"text":"进度已更新"}'}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=[]), \
             mock.patch.object(cli_client, 'search_chats', return_value=hits), \
             mock.patch.object(cli_client, 'list_messages', return_value=msgs):
            res = service.chat_messages('测试群B', limit=5)
        self.assertTrue(res['ok'])
        self.assertEqual(res['messages'][0]['sender'], '张三')
        self.assertEqual(res['messages'][0]['text'], '进度已更新')
        self.assertIn('张三：进度已更新', service.format_spoken(res))

    def test_chat_messages_resolves_contact_p2p(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        users = [{'open_id': 'ou_demo_3', 'localized_name': '张三', 'p2p_chat_id': 'oc_p2p_3'}]
        msgs = [{'message_id': 'om_2', 'sender': {'name': '张三'}, 'content': '{"text":"私聊测试消息"}'}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=users), \
             mock.patch.object(cli_client, 'search_chats', return_value=[]), \
             mock.patch.object(cli_client, 'list_chats', return_value=[]), \
             mock.patch.object(cli_client, 'list_messages', return_value=msgs) as lm:
            res = service.chat_messages('张三', limit=5)
        self.assertTrue(res['ok'])
        lm.assert_called_once_with(chat_id='oc_p2p_3', user_id='ou_demo_3', limit=5, identity='user', run_id=mock.ANY)
        self.assertIn('张三：私聊测试消息', service.format_spoken(res))

    def test_desktop_extract_lines_filters_chrome_and_noise(self):
        state = {
            'elements': [
                {'role': 'AXMenuBarItem', 'label': '文件'},
                {'role': 'AXStaticText', 'label': '消息'},
                {'role': 'AXStaticText', 'label': '演示群一'},
                {'role': 'AXStaticText', 'label': '演示群一'},
            ],
            'observations': [
                {'role': 'AXStaticText', 'value': '请查收周报草稿'},
            ],
        }
        lines = desktop_reader._extract_lines(state, limit=10)
        self.assertEqual(lines, ['演示群一', '请查收周报草稿'])

    def test_cli_json_output(self):
        fake = dict(ok=True, unread_badge='1', unread_text='未读红点：1条', mode='desktop_fallback', cli={})
        buf = io.StringIO()
        with mock.patch.object(service, 'status', return_value=fake), redirect_stdout(buf):
            code = cli.main(['--json', 'status'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue())['unread_badge'], '1')


class TestVoiceFeishuDispatch(unittest.TestCase):
    def test_locked_only_returns_dock_unread_count(self):
        heard = {'expires': 999999.0, 'locked': True}
        with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
             mock.patch.object(voice_dispatch.pending, 'heard', return_value=heard), \
             mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
             mock.patch.object(desktop_reader, 'dock_unread', return_value=('3', '未读红点：3条')), \
             mock.patch.object(service, 'overview') as ov_mock:
            res = voice_dispatch.read_feishu('')
        self.assertTrue(res['ok'])
        self.assertIn('未读红点：3条', res['words'])
        self.assertIn('锁屏不读消息正文', res['words'])
        ov_mock.assert_not_called()

    def test_unlocked_routes_search_and_sets_peek_guard(self):
        heard = {'expires': 123456.0, 'locked': False}
        fake = dict(ok=True, source='lark_cli', messages=[{'sender': '李四', 'text': '版本已打包'}])
        with tempfile.TemporaryDirectory() as td:
            peek_path = Path(td) / '.peeked'
            with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
                 mock.patch.object(voice_dispatch.pending, 'heard', return_value=heard), \
                 mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
                 mock.patch.object(voice_dispatch, '_peek', return_value=peek_path), \
                 mock.patch.object(service, 'search_messages', return_value=fake) as sm:
                res = voice_dispatch.read_feishu('搜 打包')
            self.assertTrue(res['ok'])
            sm.assert_called_once_with('打包', limit=6)
            self.assertIn('李四：版本已打包', res['words'])
            self.assertEqual(peek_path.read_text(encoding='utf-8'), '123456.0')

    def test_disabled_feishu_plugin_returns_closed_message(self):
        heard = {'expires': 123456.0, 'locked': False}
        from tower_app.features.web.core import mirror_features as features
        with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
             mock.patch.object(voice_dispatch.pending, 'heard', return_value=heard), \
             mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
             mock.patch.object(features, 'disabled', return_value=frozenset({'feishu_chat'})):
            res = voice_dispatch.read_feishu('搜 打包')
        self.assertFalse(res['ok'])
        self.assertIn('飞书消息插件未开启', res['spoken'])


if __name__ == '__main__':
    unittest.main()
