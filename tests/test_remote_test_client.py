"""新版 Mac transport 与 CLI；不连接真实 Windows。"""
import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from tower_app.remote_test import client
from tower_app.remote_test.__main__ import main


class ClientTests(unittest.TestCase):
    def test_gate_sees_reservation(self):
        self.assertEqual(client.gate({'enabled': True, 'reservation': {'id': 'x'}})['code'], 'busy')

    def test_room_leaves_space_for_the_job_and_for_linux_to_grow(self):
        for free, linux, fits in ((2.6, 0, True), (2.4, 0, False),
                                  (4.6, 2, True), (4.4, 2, False),  # 另一条路正在跑，它还会涨到 4G
                                  (2.6, 4.2, True), (2.4, 4.2, False)):
            answer = subprocess.CompletedProcess([], 0, stdout=' %d %d\n' % (free * 1024 ** 3, linux * 1024 ** 3))
            with self.subTest(free=free, linux=linux), patch.object(client.subprocess, 'run', return_value=answer):
                self.assertEqual(client.room() == '', fits)

    def test_room_unknown_is_not_taken_as_enough(self):
        for answer in ('', ' 0 0', 'boom', ' 5'):
            with self.subTest(answer=answer), patch.object(client.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7, stdout=answer)):
                self.assertRegex(client.room(), f'读不到.*退出码 7：{answer.strip()}')
        for error in (subprocess.TimeoutExpired('x', 1), FileNotFoundError('winps')):
            with self.subTest(error=error), patch.object(client.subprocess, 'run', side_effect=error):
                self.assertRegex(client.room(), '读不到.*' + type(error).__name__)

    def test_memory_is_only_asked_when_everything_else_is_ready(self):
        with patch.object(client, 'room', return_value='内存不够') as room, patch.object(client, 'status') as status:
            status.return_value = {'enabled': False}
            self.assertEqual(client.ready()[1]['code'], 'disabled')
            room.assert_not_called()
            status.return_value = {'enabled': True}
            self.assertEqual(client.ready()[1]['reason'], '内存不够')

    def test_shown_memory_is_never_rounded_up_to_the_limit(self):
        from tower_app.remote_test import memory
        self.assertIn('只剩 2.4G', memory.short(2.46, 0))

    def test_gate_says_why_it_is_full(self):
        self.assertEqual(client.gate({'enabled': True}, '内存不够')['reason'], '内存不够')
        self.assertEqual(client.gate({'enabled': False}, '内存不够')['code'], 'disabled')
        self.assertTrue(client.gate({'enabled': True})['ok'])
        self.assertNotIn('Mac', client.gate({'enabled': True})['hint'])
        self.assertIn('改在 Mac', client.gate({'enabled': True}, '内存不够')['hint'])

    def test_stop_passes_reason(self):
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess(
                [], 0, stdout='{"stopped":true}')) as remote:
            self.assertTrue(client.stop('停止')['stopped'])
            self.assertEqual(remote.call_args.args[0], ['stop', '--reason', '停止'])

    def test_zero_ssh_exit_is_not_a_test_verdict(self):
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess([], 0, stdout='log')):
            with self.assertRaises(ValueError):
                client.query('id')

    def test_run_requires_explicit_repo_and_wait(self):
        for args in (['remote', 'run', 'tests/a.py'],
                     ['remote', 'run', 'tests/a.py', '--repo', '/repo']):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)

    def test_no_prepare_install_action(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['remote', 'prepare'])

    def test_actions_list_is_valid_cli_output(self):
        with patch.object(client, 'actions', return_value=[]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['remote', 'actions']), 0)
        self.assertEqual(json.loads(output.getvalue()), [])

    def test_remote_enable_single_call_with_fixed_args(self):
        out = '{"ok":true,"enabled":true,"enable_source":"remote"}'
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess([], 0, stdout=out)) as remote:
            value = client.remote_enable('claude', 12.5, 'a' * 64)
        self.assertTrue(value['ok'])
        remote.assert_called_once()
        self.assertEqual(remote.call_args.args[0], ['enable', '--grant-host', 'claude',
                                                    '--grant-age', '12.5', '--grant-sha', 'a' * 64])

    def test_remote_enable_failure_carries_remote_code(self):
        from tower_app.remote_test.protocol import ProtocolError
        out = '{"ok":false,"code":"gui_required","reason":"窗口没开"}'
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess([], 1, stdout=out)):
            with self.assertRaises(ProtocolError) as caught:
                client.remote_enable('codex', 1, 'b' * 64)
        self.assertEqual(caught.exception.code, 'gui_required')

    def test_remote_enable_rejects_free_text_arguments(self):
        with patch.object(client, 'remote') as remote:
            for host, age, sha in [('bash', 1, 'a' * 64), ('claude', 1, '; rm -rf'), ('claude', 'x', 'a' * 64)]:
                with self.assertRaises(ValueError):
                    client.remote_enable(host, age, sha)
        remote.assert_not_called()

    def test_cli_enable_requires_grant_disable_does_not(self):
        with patch('tower_app.remote_test.chat_enable.enable',
                   return_value={'ok': False, 'code': 'not_authorized'}) as enable, \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['remote', 'enable']), 1)
        enable.assert_called_once()
        self.assertEqual(json.loads(output.getvalue())['code'], 'not_authorized')
        with patch('tower_app.remote_test.chat_enable.disable',
                   return_value={'ok': True, 'code': 'stopped'}) as disable, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(main(['remote', 'disable', '--reason', '关']), 0)
        disable.assert_called_once_with('关')

    def test_windows_enable_args_are_whitelisted(self):
        from tower_app.remote_test.__main__ import build_parser
        args = build_parser().parse_args(['enable', '--grant-host', 'claude', '--grant-age', '3',
                                          '--grant-sha', 'a' * 64])
        self.assertEqual(args.action, 'enable')
        for bad in (['enable', '--grant-host', 'bash', '--grant-age', '3', '--grant-sha', 'a' * 64],
                    ['enable', '--grant-host', 'claude', '--grant-age', '3', '--grant-sha', 'zz'],
                    ['enable', '--grant-host', 'claude', '--grant-age', '3', '--grant-sha', 'a' * 64,
                     '--cpu-percent', '80']):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                build_parser().parse_args(bad)


class Utf8ControllerTests(unittest.TestCase):
    def test_controller_command_explicitly_enables_utf8_under_isolation(self):
        import os
        import re
        import sys
        command = client.script(['channel'])
        match = re.search(r'-I -P -X utf8', command)
        self.assertIsNotNone(match, command)
        source = ('import json,sys; value=json.loads(sys.stdin.readline()); '
                  'assert sys.flags.utf8_mode==1; '
                  'assert sys.stdin.encoding.lower()=="utf-8"; '
                  'assert sys.stdout.encoding.lower()=="utf-8"; '
                  'print(json.dumps({"reason":value["manifest"]},ensure_ascii=False))')
        result = subprocess.run([sys.executable, *match.group().split(), '-c', source],
            input='{"manifest":"中文来源与取消原因"}\n', capture_output=True,
            text=True, encoding='utf-8',
            env={**os.environ, 'PYTHONIOENCODING': 'ascii', 'PYTHONUTF8': '0'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['reason'], '中文来源与取消原因')

class BoundedCliWaitTests(unittest.TestCase):
    def test_wait_keeps_same_id_after_unknown_and_returns_terminal(self):
        from unittest.mock import Mock
        from tower_app.remote_test import __main__ as entry
        clock = [0.0]
        manager = Mock()
        manager.submit.return_value = {'code': 'accepted', 'request_id': 'original'}
        manager.result.side_effect = [{'code': 'transport_unknown', 'request_id': 'original'},
                                      {'code': 'timeout', 'request_id': 'original'}]
        with patch('tower_app.remote_test.orchestrator.Manager', return_value=manager), \
             patch.object(entry, 'time', create=True) as timer, redirect_stdout(io.StringIO()) as output:
            timer.monotonic.side_effect = lambda: clock[0]
            timer.sleep.side_effect = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
            entry.main(['remote', 'run', 'tests/a.py', '--repo', '/repo', '--wait', '--timeout', '1'])
        self.assertEqual(json.loads(output.getvalue())['code'], 'timeout')
        self.assertEqual([call.args[0] for call in manager.result.call_args_list], ['original', 'original'])
        manager.submit.assert_called_once()

    def test_unknown_stops_at_outer_deadline_without_resubmission(self):
        from unittest.mock import Mock
        from tower_app.remote_test import __main__ as entry
        clock = [0.0]
        manager = Mock()
        manager.submit.return_value = {'code': 'accepted', 'request_id': 'original'}
        def unknown(*args, **kwargs):
            clock[0] += kwargs['wait']
            return {'code': 'transport_unknown', 'request_id': 'original', 'ran': None}
        manager.result.side_effect = unknown
        with patch('tower_app.remote_test.orchestrator.Manager', return_value=manager), \
             patch.object(entry, 'time', create=True) as timer, redirect_stdout(io.StringIO()) as output:
            timer.monotonic.side_effect = lambda: clock[0]
            timer.sleep.side_effect = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
            entry.main(['remote', 'run', 'tests/a.py', '--repo', '/repo', '--wait', '--timeout', '1'])
        result = json.loads(output.getvalue())
        self.assertEqual(result['code'], 'transport_unknown')
        self.assertTrue(result.get('wait_deadline_reached'))
        self.assertLessEqual(clock[0], 61.1)
        manager.submit.assert_called_once()

    def test_final_receive_has_thirty_seconds_for_cleanup(self):
        from unittest.mock import Mock
        from tower_app.remote_test import orchestrator, protocol
        with __import__('tempfile').TemporaryDirectory() as temp:
            manager = orchestrator.Manager(__import__('pathlib').Path(temp))
            record = manager.ledger.create(protocol.new_request_id(), {})
            channel = Mock()
            terminal = protocol.envelope(record['request_id'], 'timeout', ran=False)
            channel.receive.side_effect = [{'code': 'accepted', 'token': 'token', 'upload_path': 'owned'}, terminal]
            with patch.object(client, 'Channel', return_value=channel), patch.object(client, 'copy'), \
                 patch.object(orchestrator.time, 'monotonic', return_value=20), \
                 patch.object(manager, '_verify', return_value=terminal):
                manager._transmit(record, {'request_id': record['request_id']}, 'source.zip', 50)
            self.assertEqual(channel.receive.call_args_list[-1].args, (60,))
            manager.close()
