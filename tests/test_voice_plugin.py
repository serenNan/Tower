"""语音前台是插件：关掉后入口、小球、设置、地址都没有；旧路径的命令照样能用；关掉时前台一起关。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'skills/central-hub/scripts')]

from tower_app.features.web.core import mirror_features as features, mirror_nav, mirror_plugins as plugins, mirror_settings  # noqa: E402
from tower_plugins.voice import hooks, web  # noqa: E402
from tower_plugins.voice.talk import voice_front_ctl, voice_hear, voice_phone  # noqa: E402


class Switched(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'features.json'
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_FEATURES_FILE': str(self.file)}))
        features.reset()
        self.addCleanup(features.reset)

    def look(self):
        return mirror_nav.tabs('/s') + mirror_settings.inject('<html><head></head><body></body></html>')

    def test_off_leaves_nothing_behind(self):
        on = self.look()
        for mark in ('/voice/mini.js', 'href="/voice"', 'data-cat="voice"', '__tnBall'):
            self.assertIn(mark, on)
        self.file.write_text(json.dumps({'voice': False, 'wechat': False, 'feishu_chat': False}))
        features.reset()
        off = self.look()
        for mark in ('/voice/mini.js', 'href="/voice"', 'data-cat="voice"', '__tnBall=', 'data-voice-size'):
            self.assertNotIn(mark, off)
        self.assertIsNone(plugins.ask('chat.said', '〔语音〕你好', safe=True))

    def test_said_is_marked(self):
        self.assertEqual(plugins.ask('chat.said', '〔语音〕你好')['text'], '你好')
        self.assertIsNone(plugins.ask('chat.said', '你好'))


class Routes(unittest.TestCase):
    def test_only_listed_addresses(self):
        for call, path in ((web.get, '/voice/start'), (web.get, '/voice/nope'), (web.post, '/voice/log'), (web.post, '/voice/nope')):
            handler = mock.Mock()
            with mock.patch.object(web, '_routes') as routes:
                call(handler, path, 'tok')
            routes.assert_not_called()
            self.assertEqual(handler.reply.call_args[0][0], 404, path)

    def test_reply_needs_token(self):
        handler = mock.Mock(headers={'X-Board-Token': 'wrong'})
        with mock.patch.object(web, '_routes') as routes:
            web.get(handler, '/voice/reply', 'tok')
        routes().forbidden.assert_called_once_with(handler)
        routes().get.assert_not_called()


class Stop(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, voice_phone, '_off', False)

    def test_phone_stops_and_starts_again(self):
        with mock.patch.object(voice_front_ctl, 'recorded_channel', return_value='phone'), mock.patch.object(voice_phone.threading, 'Thread'), \
                mock.patch.object(hooks.threading, 'Thread'), mock.patch.object(voice_phone, '_thread', object()):
            self.assertTrue(voice_phone._wanted())
            hooks.stop()
            self.assertFalse(voice_phone._wanted())
            hooks.start()
            self.assertTrue(voice_phone._wanted())

    def test_front_is_closed_only_when_there_is_one(self):
        for channel, off, times in ((None, True, 0), ('web', True, 1), ('web', False, 0)):      # 最后一种：关了马上又打开
            with mock.patch.object(voice_phone, '_off', off), mock.patch.object(voice_front_ctl, 'recorded_channel', return_value=channel), mock.patch.object(voice_hear, 'drop') as drop, \
                    mock.patch.object(voice_front_ctl, 'stop_front', return_value={'ok': True}) as close, mock.patch('tower_plugins.voice.talk.log'):
                hooks._close()
            drop.assert_called_once()
            self.assertEqual(close.call_count, times)


class OldPaths(unittest.TestCase):
    def test_old_commands_still_work(self):
        with tempfile.TemporaryDirectory() as box:
            env = {**os.environ, 'TOWER_VOICE_TESTBOX_DIR': box, 'PYTHONIOENCODING': 'utf-8'}
            run = lambda *args: subprocess.run([sys.executable, '-m', 'tower_app.features.coordination.voice.'+args[0], *args[1:]], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            self.assertEqual(json.loads(run('voice_testbox', 'list').stdout), {'ok': True, 'items': []})
            helped = run('voice_dispatch', '--help')
            self.assertEqual(helped.returncode, 0, helped.stderr[-300:])
            self.assertIn('summary', helped.stdout)

    def test_old_import_is_the_same_module(self):
        from tower_app.features.coordination.voice import voice_testbox as old
        from tower_plugins.voice.talk import voice_testbox as new
        self.assertIs(old, new)


if __name__ == '__main__':
    unittest.main()
