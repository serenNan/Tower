"""飞书受控发送单元测试（全 mock + 脱敏演示样本，不接触真实飞书账号）。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tower_plugins.feishu_chat import cli, cli_client, sender
from tower_plugins.voice.talk import voice_confirm as pending, voice_dispatch


def _proc(stdout='', stderr='', returncode=0):
    return mock.Mock(stdout=stdout, stderr=stderr, returncode=returncode)


class TestFeishuWriteGuard(unittest.TestCase):
    def test_run_write_requires_explicit_confirm(self):
        with self.assertRaises(cli_client.FeishuError):
            cli_client.run_write(('im', '+messages-send'), ['--text=测试'], confirmed=False)

    def test_run_write_rejects_unlisted_write_commands(self):
        with self.assertRaises(cli_client.FeishuError):
            cli_client.run_write(('im', 'messages', 'delete'), [], confirmed=True)

    def test_send_message_uses_equals_flags_and_redacts_stderr(self):
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / 'feishu.log'
            with mock.patch.dict(os.environ, {'TOWER_FEISHU_LOG': str(log_file), 'TOWER_LARK_CLI': 'lark-cli'}), \
                 mock.patch('subprocess.run', return_value=_proc(stderr='error token=abc12345 oc_demo_999', returncode=1)) as run_mock:
                with self.assertRaises(cli_client.FeishuError):
                    cli_client.send_message(
                        'oc_demo_999', '-leading-dash-msg',
                        idempotency_key='tower-1234', identity='user', confirmed=True, run_id='send0001',
                    )
            cmd = run_mock.call_args.args[0]
            self.assertIn('--text=-leading-dash-msg', cmd)
            self.assertIn('--chat-id=oc_demo_999', cmd)
            self.assertIn('--idempotency-key=tower-1234', cmd)
            logged = log_file.read_text(encoding='utf-8')
            self.assertNotIn('abc12345', logged)
            self.assertNotIn('oc_demo_999', logged)
            self.assertIn('[REDACTED]', logged)

    def test_extracts_missing_send_scope_error_in_chinese(self):
        err_json = json.dumps({
            'ok': False,
            'error': {'subtype': 'missing_scope', 'missing_scopes': ['im:message.send_as_user']},
        })
        with mock.patch.dict(os.environ, {'TOWER_LARK_CLI': 'lark-cli'}), \
             mock.patch('subprocess.run', return_value=_proc(stderr=err_json, returncode=3)):
            with self.assertRaises(cli_client.FeishuError) as ctx:
                cli_client.send_message(
                    'oc_demo_1', '测试', idempotency_key='tower-1', identity='user', confirmed=True,
                )
        self.assertIn('缺少发消息权限', str(ctx.exception))


class TestFeishuSenderService(unittest.TestCase):
    def test_prepare_send_blocks_when_missing_send_as_user_scope(self):
        auth = dict(
            installed=True, user_ready=True, bot_ready=True,
            can_send_as_user=False, auth_hint='', send_scope_hint=cli_client.SEND_SCOPE_HINT,
        )
        with mock.patch.object(cli_client, 'auth_status', return_value=auth):
            res = sender.prepare_send('张三', '收到', identity='user')
        self.assertFalse(res['ok'])
        self.assertTrue(res['auth_needed'])
        self.assertIn('im:message.send_as_user', res['error'])

    def test_prepare_send_blocks_when_user_not_logged_in(self):
        auth = dict(installed=True, user_ready=False, bot_ready=True, auth_hint=cli_client.AUTH_HINT)
        with mock.patch.object(cli_client, 'auth_status', return_value=auth):
            res = sender.prepare_send('项目群', '收到', identity='user')
        self.assertFalse(res['ok'])
        self.assertTrue(res['auth_needed'])
        self.assertIn('auth login', res['error'])

    def test_prepare_send_rejects_ambiguous_chats(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        chats = [
            {'chat_id': 'oc_demo_1', 'name': '测试联调群A'},
            {'chat_id': 'oc_demo_2', 'name': '测试联调群B'},
        ]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=[]), \
             mock.patch.object(cli_client, 'search_chats', return_value=chats):
            res = sender.prepare_send('测试联调群', '收到', identity='user')
        self.assertFalse(res['ok'])
        self.assertTrue(res['ambiguous'])
        self.assertIn('请说清楚', res['error'])

    def test_prepare_send_resolves_contact_by_name(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        users = [{'open_id': 'ou_demo_1', 'localized_name': '张三', 'p2p_chat_id': 'oc_p2p_1', 'has_chatted': True}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=users), \
             mock.patch.object(cli_client, 'search_chats', return_value=[]), \
             mock.patch.object(cli_client, 'list_chats', return_value=[]):
            res = sender.prepare_send('张三', '测试一下', identity='user')
        self.assertTrue(res['ok'])
        self.assertEqual(res['target_kind'], 'chat_id')
        self.assertEqual(res['target_id'], 'oc_p2p_1')
        self.assertEqual(res['name'], '张三')

    def test_prepare_send_resolves_contact_without_p2p_uses_user_id(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        users = [{'open_id': 'ou_demo_2', 'localized_name': '李四', 'p2p_chat_id': '', 'has_chatted': False}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=users), \
             mock.patch.object(cli_client, 'search_chats', return_value=[]), \
             mock.patch.object(cli_client, 'list_chats', return_value=[]):
            res = sender.prepare_send('李四', '你好', identity='user')
        self.assertTrue(res['ok'])
        self.assertEqual(res['target_kind'], 'user_id')
        self.assertEqual(res['target_id'], 'ou_demo_2')

    def test_prepare_send_rejects_same_name_contacts_as_ambiguous(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        users = [
            {'open_id': 'ou_1', 'localized_name': '王五', 'p2p_chat_id': 'oc_1', 'has_chatted': True, 'department': '研发部'},
            {'open_id': 'ou_2', 'localized_name': '王五', 'p2p_chat_id': '', 'has_chatted': False, 'department': '产品部'},
        ]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=users), \
             mock.patch.object(cli_client, 'search_chats', return_value=[]), \
             mock.patch.object(cli_client, 'list_chats', return_value=[]):
            res = sender.prepare_send('王五', '收到', identity='user')
        self.assertFalse(res['ok'])
        self.assertTrue(res['ambiguous'])
        self.assertIn('研发部', res['error'])
        self.assertIn('产品部', res['error'])

    def test_prepare_send_fallback_excludes_p2p_and_avoids_self_collision(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        users = [{'open_id': 'ou_1', 'localized_name': '张三', 'p2p_chat_id': 'oc_p2p_1', 'has_chatted': True}]
        recent = [{'chat_id': 'oc_p2p_1', 'name': '张三', 'chat_type': 'p2p'}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=users), \
             mock.patch.object(cli_client, 'search_chats', return_value=[]), \
             mock.patch.object(cli_client, 'list_chats', return_value=recent) as lc:
            res = sender.prepare_send('张三', '你好', identity='user')
        self.assertTrue(res['ok'])
        self.assertEqual(res['target_id'], 'oc_p2p_1')
        lc.assert_called_once_with(limit=30, include_p2p=False, identity='user', run_id=mock.ANY)

    def test_prepare_send_flags_contact_and_group_same_name_conflict(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        users = [{'open_id': 'ou_1', 'localized_name': '测试对象', 'p2p_chat_id': 'oc_p2p_1'}]
        chats = [{'chat_id': 'oc_grp_1', 'name': '测试对象', 'chat_type': 'group'}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=users), \
             mock.patch.object(cli_client, 'search_chats', return_value=chats):
            res = sender.prepare_send('测试对象', '收到', identity='user')
        self.assertFalse(res['ok'])
        self.assertTrue(res['ambiguous'])
        self.assertIn('联系人', res['error'])
        self.assertIn('群聊', res['error'])

    def test_cli_client_search_users_and_by_name_only_flags(self):
        with mock.patch.dict(os.environ, {'TOWER_LARK_CLI': 'lark-cli'}), \
             mock.patch('subprocess.run', return_value=_proc(stdout='{"ok":true,"data":{"users":[],"chats":[],"messages":[]}}')) as rm:
            cli_client.search_users('-dash', limit=5)
            self.assertEqual(rm.call_args.args[0][:4], ['lark-cli', 'contact', '+search-user', '--as'])
            self.assertIn('--query=-dash', rm.call_args.args[0])
            cli_client.search_chats('测试群', by_name_only=True)
            self.assertIn('--disable-search-by-user', rm.call_args.args[0])
            cli_client.list_messages(user_id='ou_demo_1', limit=5)
            self.assertIn('--user-id=ou_demo_1', rm.call_args.args[0])

    def test_prepare_and_execute_send_flow(self):
        auth = dict(installed=True, user_ready=True, bot_ready=True, auth_hint='')
        chats = [{'chat_id': 'oc_demo_1', 'name': '测试联调群'}]
        with mock.patch.object(cli_client, 'auth_status', return_value=auth), \
             mock.patch.object(cli_client, 'search_users', return_value=[]), \
             mock.patch.object(cli_client, 'search_chats', return_value=chats):
            prep = sender.prepare_send('测试联调群', '演示进度已同步', identity='user')
        self.assertTrue(prep['ok'])
        self.assertTrue(prep['needs_confirm'])
        self.assertIn('测试联调群', prep['confirm_prompt'])
        self.assertIn('演示进度已同步', prep['confirm_prompt'])

        # 未确认必须拒绝
        denied = sender.execute_send(
            target_kind=prep['target_kind'], target_id=prep['target_id'],
            text=prep['text'], idempotency_key=prep['idempotency_key'], confirmed=False,
        )
        self.assertFalse(denied['ok'])

        # 确认后发送
        with mock.patch.object(cli_client, 'send_message', return_value={'ok': True, 'data': {'message_id': 'om_sent_1'}}) as sm:
            sent = sender.execute_send(
                target_kind=prep['target_kind'], target_id=prep['target_id'],
                text=prep['text'], idempotency_key=prep['idempotency_key'], identity='user', confirmed=True,
            )
        self.assertTrue(sent['ok'])
        self.assertEqual(sent['message_id'], 'om_sent_1')
        sm.assert_called_once()

    def test_cli_send_without_confirm_returns_code_2(self):
        prep = dict(
            ok=True, needs_confirm=True, target_kind='chat_id', target_id='oc_demo_1',
            name='测试群', text='你好', identity='user', idempotency_key='tower-1',
            confirm_prompt='要用你的飞书账号给飞书「测试群」发送：你好，确认发送吗？',
        )
        buf = io.StringIO()
        with mock.patch.object(sender, 'prepare_send', return_value=prep), \
             mock.patch.object(sender, 'execute_send') as ex_mock, \
             redirect_stdout(buf):
            code = cli.main(['send', '测试群', '你好'])
        self.assertEqual(code, 2)
        self.assertIn('确认发送吗', buf.getvalue())
        ex_mock.assert_not_called()


class TestVoiceFeishuSendConfirm(unittest.TestCase):
    def test_voice_send_blocked_when_locked(self):
        heard = {'expires': 999999.0, 'locked': True}
        with mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
             mock.patch.object(pending, 'heard', return_value=heard), \
             mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'):
            res = voice_dispatch.send_feishu('测试群', '收到')
        self.assertFalse(res['ok'])
        self.assertIn('锁着', res['spoken'])

    def test_error_while_sending_is_not_reported_as_unsent(self):
        prep = dict(ok=True, needs_confirm=True, target_kind='chat_id', target_id='oc_demo_1', name='测试群', text='你好',
                    identity='user', idempotency_key='tower-idem2', confirm_prompt='确认发送吗？')
        with tempfile.TemporaryDirectory() as td, mock.patch.object(pending, '_folder', return_value=Path(td)), \
                mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
                mock.patch.object(pending, 'heard', return_value={'expires': 999999.0, 'locked': False}), \
                mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
                mock.patch.object(sender, 'prepare_send', return_value=prep), \
                mock.patch.object(sender, 'execute_send', side_effect=TimeoutError):
            voice_dispatch.send_feishu('测试群', '你好')
            code, got = voice_dispatch.confirm(pending.current()['id'])
        self.assertEqual(code, 502)
        self.assertIn('不确定有没有发出去', str(got))

    def test_voice_send_always_creates_pending_and_executes_on_confirm(self):
        heard = {'expires': 999999.0, 'locked': False}
        prep = dict(
            ok=True, needs_confirm=True, target_kind='chat_id', target_id='oc_demo_1',
            name='测试群', text='下午三点评审', identity='user', idempotency_key='tower-idem1',
            confirm_prompt='要用你的飞书账号给飞书「测试群」发送：下午三点评审，确认发送吗？',
        )
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(pending, '_folder', return_value=Path(td)), \
                 mock.patch.object(voice_dispatch, '_prompts', return_value=[]), \
                 mock.patch.object(pending, 'heard', return_value=heard), \
                 mock.patch.object(voice_dispatch.front, 'recorded_channel', return_value='web'), \
                 mock.patch.object(sender, 'prepare_send', return_value=prep), \
                 mock.patch.object(sender, 'execute_send', return_value=dict(ok=True, message_id='om_1')) as ex_mock:
                res = voice_dispatch.send_feishu('测试群', '下午三点评审')
                self.assertFalse(res['ok'])
                self.assertTrue(res['needs_confirm'])
                ex_mock.assert_not_called()

                cur = pending.current()
                self.assertIsNotNone(cur)
                self.assertEqual(cur['identity'][0], 'feishu')

                # 锁屏时即使口头说确认也拒绝发送
                locked_reply = voice_dispatch.decide('确认', locked=True)
                self.assertIn('锁着', locked_reply)
                ex_mock.assert_not_called()

                # 解锁后确认才真正执行发送
                code, done = voice_dispatch.confirm(cur['id'])
                self.assertEqual(code, 200)
                self.assertTrue(done['ok'])
                self.assertIn('已发给飞书测试群', done['spoken'])
                ex_mock.assert_called_once()


if __name__ == '__main__':
    unittest.main()
