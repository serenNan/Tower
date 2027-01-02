"""会话原话授权：grants 存取、hook 入口、enable/disable 编排（不连真实 Windows）。"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / 'skills/central-hub/scripts/remote_test_grant.py'


class GrantEnv(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = patch.dict(os.environ, {'TOWER_REMOTE_TEST_GRANTS': str(Path(self.temp.name) / 'grants')})
        patcher.start()
        self.addCleanup(patcher.stop)


class GrantStoreTests(GrantEnv):
    def test_only_fixed_phrase_counts(self):
        from tower_app.remote_test import grants
        self.assertTrue(grants.is_enable_phrase('请 打开分担 谢谢'))
        for text in ('打开 分担', '开启分担', '打开测试分担', '关闭分担', '', None, 'enable remote test'):
            self.assertFalse(grants.is_enable_phrase(text), text)

    def test_questions_and_negations_do_not_count(self):
        from tower_app.remote_test import grants
        for text in ('别打开分担', '不要打开分担', '说打开分担会怎样？', '打开分担吗', '打开分担?',
                     '怎么打开分担', '会不会打开分担', '我没打开分担'):
            self.assertFalse(grants.is_enable_phrase(text), text)
        for text in ('打开分担', '打开分担，跑下测试', '好，打开分担'):
            self.assertTrue(grants.is_enable_phrase(text), text)

    def test_record_prunes_files_older_than_a_day(self):
        import time
        from tower_app.remote_test import grants
        folder = grants.grant_dir()
        grants.record('claude', 'old', '打开分担', now=time.time())
        old_grant = next(folder.glob('grant-*.json'))
        old_used = folder / 'grant-dead.used'
        old_used.write_text('{}')
        recent_used = folder / 'grant-recent.used'
        recent_used.write_text('{}')
        stale = time.time() - 2 * 86400
        for path in (old_grant, old_used):
            os.utime(path, (stale, stale))
        grants.record('codex', 'new', '打开分担', now=time.time())
        names = {p.name for p in folder.iterdir()}
        self.assertNotIn(old_grant.name, names)
        self.assertNotIn('grant-dead.used', names)
        self.assertIn('grant-recent.used', names)
        self.assertEqual(len(list(folder.glob('grant-*.json'))), 1)
        self.assertIn('audit.jsonl', names)

    def test_audit_rotates_over_1mb_keeping_one_copy(self):
        from tower_app.remote_test import grants
        folder = grants.grant_dir()
        grants.audit('seed')
        audit = folder / 'audit.jsonl'
        audit.write_text('x' * (1024 * 1024 + 1) + '\n')
        grants.audit('after_rotate')
        rotated = folder / 'audit.jsonl.1'
        self.assertTrue(rotated.exists())
        self.assertGreater(rotated.stat().st_size, 1024 * 1024)
        self.assertEqual(stat.S_IMODE(rotated.stat().st_mode), 0o600)
        lines = audit.read_text('utf-8').splitlines()
        self.assertEqual([json.loads(x)['event'] for x in lines], ['after_rotate'])
        audit.write_text('y' * (1024 * 1024 + 1) + '\n')
        grants.audit('again')
        self.assertTrue(rotated.read_text().startswith('y'))  # 只留一份，旧的被覆盖
        self.assertFalse((folder / 'audit.jsonl.2').exists())

    def test_no_phrase_no_grant_file(self):
        from tower_app.remote_test import grants
        self.assertIsNone(grants.record_if_phrase('claude', 's1', '你好'))
        self.assertIsNone(grants.latest())

    def test_valid_within_window_then_expired(self):
        from tower_app.remote_test import grants
        grants.record('claude', 's1', '打开分担', now=1000)
        got = grants.latest(now=1000 + 299)
        self.assertEqual((got['host'], got['session_id']), ('claude', 's1'))
        self.assertIsNone(grants.latest(now=1000 + 301))

    def test_consume_once(self):
        from tower_app.remote_test import grants
        grants.record('codex', 's2', '打开分担', now=1000)
        got = grants.latest(now=1001)
        self.assertTrue(grants.consume(got, now=1002))
        self.assertFalse(grants.consume(got, now=1003))
        self.assertIsNone(grants.latest(now=1004))

    def test_latest_picks_newest_unconsumed(self):
        from tower_app.remote_test import grants
        grants.record('claude', 'old', '打开分担', now=1000)
        grants.record('codex', 'new', '打开分担', now=1100)
        self.assertEqual(grants.latest(now=1101)['session_id'], 'new')

    def test_permissions_and_fields(self):
        from tower_app.remote_test import grants
        path = grants.record('claude', 'sess-1', '请打开分担' + 'x' * 300, now=1000)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        data = json.loads(path.read_text('utf-8'))
        self.assertEqual(len(data['prompt_sha256']), 64)
        self.assertLessEqual(len(data['prompt_excerpt']), 120)
        self.assertNotIn('sess-1', path.name)

    def test_audit_appends_0600(self):
        from tower_app.remote_test import grants
        grants.audit('enable_denied', code='not_authorized')
        grants.audit('disable')
        audit = grants.grant_dir() / 'audit.jsonl'
        self.assertEqual(stat.S_IMODE(audit.stat().st_mode), 0o600)
        lines = [json.loads(x) for x in audit.read_text('utf-8').splitlines()]
        self.assertEqual([x['event'] for x in lines], ['enable_denied', 'disable'])


class HookTests(GrantEnv):
    def run_hook(self, payload, host='claude', raw=None):
        env = {**os.environ, 'PYTHONPATH': str(ROOT)}
        return subprocess.run([sys.executable, str(HOOK), '--host', host],
                              input=raw if raw is not None else json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=20)

    def grant_files(self):
        folder = Path(os.environ['TOWER_REMOTE_TEST_GRANTS'])
        return sorted(folder.glob('grant-*.json')) if folder.exists() else []

    def test_claude_prompt_field_writes_grant(self):
        result = self.run_hook({'session_id': 'abc', 'prompt': '打开分担'})
        self.assertEqual((result.returncode, result.stdout), (0, ''))
        self.assertEqual(len(self.grant_files()), 1)

    def test_codex_message_field_and_host(self):
        self.run_hook({'session_id': 'cx', 'message': '好的，打开分担'}, host='codex')
        data = json.loads(self.grant_files()[0].read_text('utf-8'))
        self.assertEqual(data['host'], 'codex')

    def test_bad_input_is_silent_and_writes_nothing(self):
        for raw in ('', '{bad', '[]', '{"prompt": 5}', json.dumps({'prompt': '你好'})):
            result = self.run_hook(None, raw=raw)
            self.assertEqual((result.returncode, result.stdout), (0, ''), raw)
        self.assertEqual(self.grant_files(), [])

    def test_unknown_host_writes_nothing(self):
        self.run_hook({'session_id': 'x', 'prompt': '打开分担'}, host='opencode')
        self.assertEqual(self.grant_files(), [])


class ChatEnableTests(GrantEnv):
    def test_enable_without_grant_makes_zero_client_calls(self):
        from tower_app.remote_test import chat_enable, client
        with patch.object(client, 'remote') as remote, patch.object(client, 'remote_enable') as ren, \
             patch.object(subprocess, 'run') as run:
            value = chat_enable.enable()
        self.assertFalse(value['ok'])
        self.assertEqual(value['code'], 'not_authorized')
        remote.assert_not_called()
        ren.assert_not_called()
        run.assert_not_called()

    def test_enable_success_consumes_and_reports_source(self):
        from tower_app.remote_test import chat_enable, client, grants
        grants.record('claude', 'sess-abcdef', '打开分担', now=1000)
        with patch.object(grants.time, 'time', return_value=1010), \
             patch.object(client, 'remote_enable', return_value={'ok': True, 'enabled': True,
                          'enable_source': 'remote', 'cpu_percent': 50}) as ren:
            value = chat_enable.enable()
        self.assertTrue(value['ok'])
        self.assertEqual(value['grant_source']['host'], 'claude')
        self.assertEqual(value['grant_source']['session_prefix'], 'sess-abc')
        self.assertIn('打开分担', value['grant_source']['prompt_excerpt'])
        self.assertEqual(ren.call_args.args[0], 'claude')
        self.assertAlmostEqual(ren.call_args.args[1], 10, delta=1)
        with patch.object(grants.time, 'time', return_value=1011):
            self.assertIsNone(grants.latest())

    def test_policy_refusal_does_not_consume(self):
        from tower_app.remote_test import chat_enable, client, grants
        from tower_app.remote_test.protocol import ProtocolError
        grants.record('claude', 's', '打开分担', now=1000)
        with patch.object(grants.time, 'time', return_value=1010), \
             patch.object(client, 'remote_enable', side_effect=ProtocolError('gui_required', '窗口没开')):
            value = chat_enable.enable()
            self.assertEqual((value['ok'], value['code']), (False, 'gui_required'))
            self.assertIsNotNone(grants.latest())

    def test_denied_attempt_is_audited(self):
        from tower_app.remote_test import chat_enable, grants
        chat_enable.enable()
        events = [json.loads(x) for x in (grants.grant_dir() / 'audit.jsonl').read_text('utf-8').splitlines()]
        self.assertEqual(events[-1]['code'], 'not_authorized')

    def test_disable_needs_no_grant_and_is_idempotent(self):
        from tower_app.remote_test import chat_enable, client
        with patch.object(client, 'status', return_value={'enabled': False, 'active': None}), \
             patch.object(client, 'stop') as stop:
            value = chat_enable.disable('用户说关闭分担')
        self.assertEqual((value['ok'], value['code']), (True, 'already_disabled'))
        stop.assert_not_called()
        with patch.object(client, 'status', return_value={'enabled': True, 'active': None}), \
             patch.object(client, 'stop', return_value={'stopped': True, 'code': 'stopped'}) as stop:
            value = chat_enable.disable('用户说关闭分担')
        self.assertTrue(value['ok'])
        stop.assert_called_once_with('用户说关闭分担')


if __name__ == '__main__':
    unittest.main()
