"""网页这边怎么用 Windows 念字：真的起一个常驻进程、走真的本机套接字，只把 ssh 换成照单回话的假货。"""
import json
import os
import signal
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_voice_windows_keep import SSH
from tower_plugins.voice.talk import voice_web_audio as audio, voice_windows as windows

keep = windows.keep


class Windows(unittest.TestCase):
    def setUp(self):
        # 套接字的完整路径最多一百来个字，系统临时目录可能就占满了
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp', ignore_cleanup_errors=True)))
        (self.root/'ssh').write_text(SSH.format(python=sys.executable))
        (self.root/'ssh').chmod(0o755)
        (self.root/'plan').write_text('{}')
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root), TOWER_VOICE_WINDOWS=r'pc D:\念\run.exe D:\念\声音',
                                     PATH=f'{self.root}:{os.environ["PATH"]}'))
        self.enterContext(patch.object(windows, '_fresh', True))
        self.enterContext(patch.object(windows, '_started', float('-inf')))
        self.keepers = []
        self.enterContext(patch.object(windows.subprocess, 'Popen', side_effect=lambda *args, make=windows.subprocess.Popen, **how: self.keepers.append(make(*args, **how)) or self.keepers[-1]))
        self.addCleanup(self.stop)

    def stop(self):
        for keeper in self.keepers:
            if keeper.poll() is None:
                os.killpg(keeper.pid, signal.SIGKILL)      # 连它起的假 ssh 一起
            keeper.wait(10)

    def rows(self, name):
        path = self.root/name
        return path.read_text().splitlines() if path.exists() else []

    def until(self, check, seconds=30):
        end = time.monotonic()+seconds
        while not check():
            self.assertLess(time.monotonic(), end, '等太久')
            time.sleep(.02)

    def restart(self):
        """网页服务重启：内存里记的全没了。"""
        windows._started, windows._fresh = float('-inf'), True

    def test_a_web_restart_does_not_lose_the_voice(self):
        self.assertEqual(windows.state(), 'off')
        self.assertFalse(windows.warm('xiaohei'))
        self.assertEqual(windows.state(), 'loading')
        self.until(lambda: windows.warm('xiaohei'))
        self.assertEqual(windows.say('xiaohei', '你好', pace=5), '你好'.encode()*20000)
        self.restart()
        self.assertEqual(windows.state(), 'ready')                                       # 一起来就能念
        windows.resume()
        self.assertEqual(windows.say('xiaobai', '再见'), '再见'.encode()*20000)
        self.assertEqual((len(self.keepers), len(self.rows('starts'))), (1, 1))
        self.assertNotEqual(os.getpgid(self.keepers[0].pid), os.getpgid(0))              # 自成一组：系统重启网页服务时按组清，带不走它
        self.assertEqual(json.loads(self.rows('asked')[0])['pace'], 1.15)
        self.assertEqual(keep.place('sock').stat().st_mode & 0o777, 0o600)
        self.assertNotRegex('\n'.join(self.rows('voice-assistant.log')), '你好|再见')

    def test_said_before_is_not_made_again(self):
        """念过的短句存着直接用，连着没连着都行；快慢不同、换了原声的重新念；最多存那么多。"""
        (self.root/'plan').write_text('{"marks":{"xiaohei":"一"}}')
        self.until(lambda: windows.warm('xiaohei'))
        asked = lambda: [json.loads(row)['text'] for row in self.rows('asked')]
        for _ in range(3):
            self.assertEqual(windows.say('xiaohei', '好的'), '好的'.encode()*20000)
        self.assertEqual(asked(), ['好的'])
        windows.say('xiaohei', '好的', pace=5)
        for _ in range(2):
            windows.say('xiaobai', '好的')                                               # 那头没报记号的不存
            windows.say('xiaohei', '长'*(windows.SHORT+1))                              # 长的难得重样，不存
            self.assertIsNone(windows.say('xiaohei', '念不出'))
        self.assertEqual(len(asked()), 8)
        self.assertNotRegex('\n'.join([*self.rows('voice-assistant.log'), *(str(path) for path in self.root.rglob('*'))]), '好的')
        windows.say('xiaohei', '好的', loud=5)
        self.assertEqual(len(asked()), 9)
        for age, spot in enumerate(sorted(keep.place('said').iterdir())):
            os.utime(spot, (1000-age, 1000-age))
        windows.say('xiaohei', '好的')                                                   # 刚用过的不清
        with patch.object(windows, 'KEPT', 2):
            windows.say('xiaohei', '再来')
        self.assertEqual({path.stem for path in keep.place('said').iterdir()}, {windows._spot('xiaohei', text, 0, 0).stem for text in ('好的', '再来')})
        with patch.dict(os.environ, TOWER_VOICE_WINDOWS=''):
            self.assertIsNone(windows._spot('xiaohei', '好的', 0, 0))                     # 停用了就不再用它的声音
        self.stop()
        with patch.object(windows, '_start') as start:
            self.assertEqual(windows.say('xiaohei', '再来'), '再来'.encode()*20000)        # 那头没开也是自己的声音，顺便叫起来
        start.assert_called_once_with('xiaohei')
        keep.place('marks').write_text('{"xiaohei":"二"}')
        windows._started = float('-inf')
        self.until(lambda: windows.warm('xiaohei'))
        self.assertEqual(json.loads(keep.place('marks').read_text()), {'xiaohei': '一'})    # 每回装好都记新的
        keep.place('marks').write_text('{"xiaohei":"二"}')
        before = len(asked())
        windows.say('xiaohei', '再来')
        self.assertEqual(len(asked()), before+1)

    def test_cut_off_mid_sentence_is_harmless(self):
        self.until(lambda: windows.warm('xiaohei'))
        with patch.object(keep, 'SAY_S', -2.4):                                          # 网页那头没等到就走了
            self.assertIsNone(windows.say('xiaohei', '很慢'))
        self.restart()
        self.until(lambda: windows.say('xiaohei', '好') == '好'.encode()*20000)            # 拿到的不是上一句
        self.assertEqual(len(self.rows('starts')), 1)

    def test_everyone_asks_at_once(self):
        got = []
        threads = [threading.Thread(target=lambda: got.append(windows.warm('xiaohei'))) for _ in range(6)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.until(lambda: windows.warm('xiaohei'))
        self.assertEqual((len(self.keepers), len(self.rows('starts'))), (1, 1))
        windows._started = float('-inf')
        windows._start('xiaohei')                                                        # 万一多叫了一个：已经有了，它自己退
        self.assertEqual(self.keepers[1].wait(15), 0)
        self.assertEqual(windows.state(), 'ready')
        self.assertEqual(len(self.rows('starts')), 1)

    def test_old_code_steps_aside(self):
        """网页带来的版本对不上：自己真的旧了才让位；刚合了新代码、网页还没重启时，新的照常回。"""
        for on_disk, old in (('mine', False), ('new', True)):
            over, (web, link) = threading.Event(), socket.socketpair()
            with web, patch.object(keep, 'VERSION', 'mine'), patch.object(keep, 'version', return_value=on_disk), patch.object(keep, '_over', over):
                web.sendall(b'{"do":"state","version":"web"}\n')
                keep._answer(link)
                self.assertEqual(('old' in json.loads(web.recv(100)), over.is_set()), (old, old))

    def keeping(self, line, over):
        for name, value in (('REST_S', 1.5), ('_line', line), ('_over', over), ('warm', lambda voice: None)):
            self.enterContext(patch.object(keep, name, value))
        drop = self.enterContext(patch.object(keep, '_drop'))
        thread = threading.Thread(target=keep.main, args=('xiaohei',), daemon=True)
        thread.start()
        self.until(lambda: keep.place('sock').exists())
        time.sleep(2.5)
        return thread, drop

    def test_stays_while_connected_and_leaves_after(self):
        thread, _ = self.keeping(object(), threading.Event())
        self.assertTrue(thread.is_alive())
        keep._line = None
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertFalse(keep.place('sock').exists())

    def test_drops_the_line_when_stepping_aside(self):
        line, over = object(), threading.Event()
        thread, drop = self.keeping(line, over)
        over.set()
        thread.join(10)
        drop.assert_called_once_with(line, '换新的')
        self.assertFalse(keep.place('sock').exists())

    def test_cannot_start_the_keeper(self):
        with patch.object(windows.subprocess, 'Popen', side_effect=BlockingIOError):
            self.assertIsNone(windows.say('xiaohei', '好'))                                # 照样换别人念，不报错
        self.assertRegex(self.rows('voice-assistant.log')[-1], '叫不起常驻的 BlockingIOError')

    def test_keeper_gone_comes_back(self):
        self.until(lambda: windows.warm('xiaohei'))
        os.killpg(self.keepers[0].pid, signal.SIGKILL)                                   # 套接字文件还在，没人听
        self.keepers[0].wait(10)
        windows._started = float('-inf')
        self.assertEqual(windows.state(), 'off')
        self.assertIsNone(windows.say('xiaohei', '好'))
        self.until(lambda: windows.warm('xiaohei'))
        self.assertTrue(windows.say('xiaohei', '好'))

    def test_picks_up_after_the_mac_restarts(self):
        with patch.object(windows, 'warm') as warm:
            windows.resume()                                                             # 从没用过
            for voice, age, wanted in (('xiaobai', keep.IDLE_S+5, 0), ('xiaobai', 60, 1), ('没有这个', 60, 0)):
                warm.reset_mock()
                self.restart()
                keep.place('last').write_text(voice)
                os.utime(keep.place('last'), (time.time()-age,)*2)
                windows.resume()
                windows.resume()                                                         # 只在服务刚起来时管一次
                self.assertEqual(warm.call_count, wanted, (voice, age))

    def test_not_set_up(self):
        for value in ('', 'pc'):
            with patch.dict(os.environ, TOWER_VOICE_WINDOWS=value):
                self.assertFalse(windows.warm('xiaohei'))
                self.assertIsNone(windows.say('xiaohei', '好'))
        self.assertEqual(self.keepers, [])

    def test_stand_in_is_told_apart(self):
        with patch.object(audio, 'synthesize', return_value=(b'edge', 'audio/mpeg')) as edge:
            with patch.object(windows, 'say', return_value=b'own') as say:
                self.assertEqual(audio.speak('**好**', voice='xiaohei', pace=5), (b'own', 'audio/mpeg', False))
                say.assert_called_once_with('xiaohei', '好', pace=5)                        # 排版符号先去掉
                edge.assert_not_called()
                say.reset_mock()
                self.assertTrue(audio.speak('`', voice='xiaohei')[2])                      # 没有能念的字
                self.assertEqual(audio.speak('好', voice='xiaoyi'), (b'edge', 'audio/mpeg', False))
                say.assert_not_called()
            with patch.object(windows, 'say', return_value=None):
                self.assertEqual(audio.speak('好', voice='shanxin'), (b'edge', 'audio/mpeg', True))
        self.assertEqual({audio.VOICES[voice] for voice in windows.VOICES}, {audio.VOICES['xiaoyi']})

    def test_prepare_skips_the_stand_in_once_loaded(self):
        with patch.object(audio.subprocess, 'Popen') as edge, patch.object(audio, '_warm', None), patch.dict(os.environ, TOWER_VOICE_TTS_PYTHON=sys.executable):
            for loaded in (True, False):
                with patch.object(windows, 'warm', return_value=loaded) as warm:
                    audio.prepare('xiaobai')
                warm.assert_called_once_with('xiaobai')
                self.assertEqual(edge.called, not loaded)
