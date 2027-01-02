import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import voice_bridge as bridge


class Bridge(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=folder.name, TOWER_VOICE_USER_ID='123'))
        self.http = self.enterContext(patch.object(bridge, 'urlopen'))
        self.enterContext(patch.object(bridge, 'ROOT', Path(folder.name)))
        self.read = self.http.return_value.__enter__.return_value.read

    def test_partial(self):
        self.read.side_effect = [OSError(), b'{"speak":false}']
        state = bridge.status()
        self.assertTrue(state['online'])
        self.assertIsNone(state['wake'])
        self.assertIs(state['speak'], False)

    def test_bad_response(self):
        self.read.side_effect = [b'[]', b'bad']
        self.assertFalse(bridge.status()['online'])

    def test_posts(self):
        self.read.side_effect = [b'{"ok":true}', b'{"wake":false}', b'{"speak":true}', b'{"ok":true}']
        for result in (bridge.call(), bridge.set_mode(False), bridge.set_speak(True), bridge.hangup()):
            self.assertTrue(result['ok'])
        self.assertEqual([json.loads(item.args[0].data) for item in self.http.call_args_list],
                         [{'user_id': 123}, {'wake': False}, {'on': True}, {}])

    def test_call_target_comes_from_local_config(self):
        self.read.return_value = b'{"ok":true}'
        with patch.dict(os.environ, TELEGRAM_CHAT_ID='456'):
            del os.environ['TOWER_VOICE_USER_ID']
            self.assertTrue(bridge.call()['ok'])  # 没单独配：打给私聊号
            self.assertEqual(json.loads(self.http.call_args.args[0].data), {'user_id': 456})
            self.http.reset_mock()
            for env in ({'TOWER_VOICE_USER_ID': ''}, {'TELEGRAM_CHAT_ID': '-100123'}, {'TELEGRAM_CHAT_ID': ''}):
                with self.subTest(env=env), patch.dict(os.environ, env):  # 显式停用、群号、没配都不许拨
                    self.assertFalse(bridge.call()['ok'])
            self.http.assert_not_called()

    def test_timeout(self):
        self.http.side_effect = TimeoutError()
        self.assertFalse(bridge.call()['ok'])
        self.assertFalse(bridge.status()['online'])

    def test_outbound_signal_consumed_once(self):
        bridge.notify_connected()
        self.assertTrue(bridge.wait()['connected'])
        self.http.assert_not_called()
        self.read.return_value = b'{"incoming":true}'
        self.assertTrue(bridge.wait()['incoming'])
        self.http.assert_called_once()

    def test_new_call_tells_unknown_from_no(self):
        self.read.side_effect = [b'{"timeout":true}', b'{"incoming":true}', TimeoutError()]
        self.assertIs(bridge.new_call(), False)
        self.assertIs(bridge.new_call(), True)
        self.assertIsNone(bridge.new_call())

    def test_wait_stops_when_front_closed(self):
        self.read.return_value = b'{"timeout":true}'
        alive = iter([True, True, False])
        self.assertTrue(bridge.wait(lambda: next(alive))['timeout'])
        self.assertEqual(self.http.call_count, 2)

    def test_idle_wait_does_not_flood_log(self):
        self.read.return_value = b'{"timeout":true}'
        bridge.wait()
        self.assertFalse((Path(os.environ['TOWER_LOG_DIR'])/'voice-assistant.log').exists())

    def test_dial_cancelled_mid_flight_sends_cleanup_hangup(self):
        gen = bridge.begin_call()
        calls = []

        def fake_call():
            calls.append('call')
            bridge.hangup()
            return {'ok': True}

        with patch.object(bridge, 'call', side_effect=fake_call), \
                patch.object(bridge, '_request', side_effect=lambda p, *a, **kw: calls.append(p) or {'ok': True}):
            res = bridge.dial(gen)
        self.assertFalse(res['ok'])
        self.assertEqual(calls, ['call', '/hangup', '/hangup'])
        self.assertFalse(bridge._signal().exists())

    def test_dial_timeout_after_cancel_still_cleans_up_and_blocks_redial(self):
        gen = bridge.begin_call()
        calls, redial = [], []

        def fake_call():
            calls.append('call')
            bridge.hangup()
            redial.append(bridge.dial(bridge.begin_call()))
            return {'ok': False, 'error': '拨号未确认，请勿重拨'}

        with patch.object(bridge, 'call', side_effect=fake_call), \
                patch.object(bridge, '_request', side_effect=lambda p, *a, **kw: calls.append(p) or {'ok': True}):
            res = bridge.dial(gen)
        self.assertFalse(res['ok'])
        self.assertEqual(calls, ['call', '/hangup', '/hangup'])
        self.assertFalse(redial[0]['ok'])
        self.assertIn('稍后', redial[0]['error'])

    def test_redial_blocked_while_initial_hangup_in_flight(self):
        import threading
        started, release = threading.Event(), threading.Event()
        gen = bridge.begin_call()

        def slow_req(path, *a, **kw):
            if path == '/hangup' and not started.is_set():
                started.set()
                release.wait(2)
            return {'ok': True}

        with patch.object(bridge, '_request', side_effect=slow_req), \
                patch.object(bridge, 'call', side_effect=lambda: (started.wait(2), {'ok': True})[1]):
            t = threading.Thread(target=bridge.hangup)
            t.start()
            self.assertTrue(started.wait(2))
            self.assertFalse(bridge.dial(gen)['ok'])
            blocked = bridge.dial(bridge.begin_call())
            self.assertFalse(blocked['ok'])
            self.assertIn('稍后', blocked['error'])
            release.set()
            t.join(2)

    def test_hangup_unlink_error_does_not_leak_counter(self):
        with patch.object(Path, 'unlink', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                bridge.hangup()
        self.read.return_value = b'{"ok":true}'
        self.assertTrue(bridge.dial(bridge.begin_call())['ok'])
