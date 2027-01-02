"""Windows 听写：真的起进程、走真的管道，只把 ssh 换成照单回话的假货；那头的收发也真跑，只换掉识别程序。"""
import io
import json
import os
import signal
import socket
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import voice_asr as asr, voice_hear as hear, voice_hear_keep as keep, voice_hear_serve as serve, voice_sherpa as sherpa

SSH = '''#!{python}
import json, os, pathlib, sys, time
root = pathlib.Path(__file__).parent
with open(root/'starts', 'a') as out:
    print(json.dumps(sys.argv[1:]), file=out)
plan = json.loads((root/'plan').read_text())
time.sleep(plan.get('load', 0))
if plan.get('broken'):
    print('Permission denied (publickey).', file=sys.stderr)
    sys.exit(255)
out, lines = sys.stdout.buffer, sys.stdin.buffer
out.write(json.dumps(plan.get('hello', dict(ok=True, ready=True))).encode()+b'\\n'); out.flush()
while line := lines.readline():
    plan = json.loads((root/'plan').read_text())
    head = json.loads(line)
    wav = lines.read(head['size'])
    with open(root/'asked', 'a') as got:
        print(json.dumps([len(wav), head['names']]), file=got)
    if plan.get('stuck'):
        time.sleep(60)
    if plan.get('dies'):
        sys.exit(1)
    answer = plan.get('answer', dict(ok=True, text='先停放会话'))
    if plan.get('late'):
        with open(root/'nth', 'a+') as nth:
            nth.seek(0); n = len(nth.read()); nth.write('x')
        if n % 2 == 0:
            time.sleep(plan['late'])
        answer = dict(ok=True, text=plan['answers'][n % 2])
    out.write(json.dumps(answer).encode()+b'\\n'); out.flush()
'''


class Base(unittest.TestCase):
    def setUp(self):
        # 套接字的完整路径最多一百来个字，系统临时目录可能就占满了
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp', ignore_cleanup_errors=True)))
        (self.root/'ssh').write_text(SSH.format(python=sys.executable))
        (self.root/'ssh').chmod(0o755)
        self.plan()
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root), TOWER_VOICE_HEAR_WINDOWS=r'pc D:\听\run.exe D:\听\serve.py',
                                     PATH=f'{self.root}:{os.environ["PATH"]}'))

    def plan(self, **plan):
        (self.root/'plan').write_text(json.dumps(plan))

    def log(self):
        path = self.root/'voice-assistant.log'
        return path.read_text() if path.exists() else ''

    def rows(self, name):
        path = self.root/name
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def until(self, check, seconds=30):
        end = time.monotonic()+seconds
        while not check():
            self.assertLess(time.monotonic(), end, '等太久')
            time.sleep(.02)


class Keep(Base):
    """常驻进程守着的那条长连接。"""

    def setUp(self):
        super().setUp()
        for name, value in (('_line', None), ('_sick', float('-inf'))):
            self.enterContext(patch.object(keep, name, value))
        self.lines = []
        self.enterContext(patch.object(keep.shared, '_Line', side_effect=lambda *args, make=keep.shared._Line: self.lines.append(make(*args)) or self.lines[-1]))
        self.addCleanup(self.stop)

    def stop(self):
        for line in self.lines:
            keep._drop(line, '测试收尾')
        self.until(lambda: self.log().count('断开') >= len(self.lines))      # 等它写完日志再删临时目录

    def loaded(self):
        keep.warm()
        self.until(keep.ready)
        return keep._line

    def test_hears_over_one_connection(self):
        wav = b'w'*400000                                                                # 比管道一次能装的大得多
        self.assertEqual(keep.hear(wav, ['论文 完善', '总管'], wait=20), '先停放会话')         # 还在装就等它一下，不丢头一句
        self.assertEqual(keep.hear(b'w'*10), '先停放会话')
        self.assertEqual(self.rows('asked'), [[400000, ['论文 完善', '总管']], [10, []]])
        (args,) = self.rows('starts')
        self.assertEqual(args[-2:], ['pc', r'D:\听\run.exe D:\听\serve.py'])
        self.assertRegex(self.log(), 'windows 听写装好')
        self.assertNotRegex(self.log(), '停放|论文')                                       # 听到的话不进日志

    def test_late_answer_keeps_the_connection(self):
        """偶尔一句慢了：这句让 Mac 听，连接留着；晚到的那句丢掉，不当成下一句。"""
        for live in (True, False):
            with self.subTest(live):
                line = self.loaded()
                self.plan(late=1, answers=['晚到的', '新的'])
                with patch.object(keep, 'ANSWER_S', .3):
                    self.assertIsNone(keep.hear(b'w', live=live))
                self.assertFalse(keep.ready())                                           # 还欠着一句：边听边显示的先让开
                self.assertFalse(keep.sick())
                self.assertEqual(keep.hear(b'w'), '新的')
                self.assertIs(keep._line, line)
                self.assertTrue(keep.ready())
                self.plan()
                keep._drop(line, '换下一种')
        self.assertEqual(self.log().count('才听完'), 2)

    def test_still_owing_does_not_pile_up(self):
        self.loaded()
        self.plan(stuck=True)
        with patch.object(keep, 'ANSWER_S', .2):
            self.assertIsNone(keep.hear(b'w'))
            self.assertIsNone(keep.hear(b'w'))
        self.assertEqual(len(self.rows('asked')), 1)                                     # 上一句没听完，不接着塞

    def test_stuck_is_dropped_without_anyone_asking(self):
        self.loaded()
        self.plan(stuck=True)
        with patch.object(keep, 'ANSWER_S', .2), patch.object(keep, 'STUCK_S', .5):
            self.assertIsNone(keep.hear(b'w'))
            self.until(lambda: keep._line is None)
        self.assertTrue(keep.sick())                                                     # 真卡死才歇一会儿
        self.assertIsNone(keep.warm())

    def test_no_new_clip_when_waiting_used_up_the_time(self):
        """等欠着的那句就快把时间等完了：不再塞新的，免得又欠一句。"""
        line = self.loaded()
        self.plan(late=1, answers=['晚到的', '不该问到'])
        with patch.object(keep, 'ANSWER_S', .2):
            self.assertIsNone(keep.hear(b'w'))
        with patch.object(keep, 'ANSWER_S', 1.1):
            self.assertIsNone(keep.hear(b'w'))
        self.assertEqual(len(self.rows('asked')), 1)
        self.assertIsNone(line.owed)
        self.assertIs(keep._line, line)

    def test_stuck_is_dropped_while_people_keep_asking(self):
        self.loaded()
        self.plan(stuck=True)
        with patch.object(keep, 'ANSWER_S', .2), patch.object(keep, 'STUCK_S', .5), patch.object(keep, '_check'):
            for _ in range(5):
                self.assertIsNone(keep.hear(b'w'))
        self.assertIsNone(keep._line)
        self.assertTrue(keep.sick())

    def test_connection_gone_while_waiting_its_turn(self):
        line, got = self.loaded(), []
        with keep._hearing:
            thread = threading.Thread(target=lambda: got.append(keep.hear(b'w')))
            thread.start()
            time.sleep(.3)
            keep._drop(line, '换到 Mac 听')
        thread.join(10)
        self.assertEqual(got, [None])
        self.assertNotIn('ValueError', self.log())

    def test_silence_is_not_a_failure(self):
        self.plan(answer=dict(ok=True, text=''))
        self.assertEqual(keep.hear(b'w', wait=20), '')

    def test_gives_up_so_the_mac_can_take_over(self):
        for plan, sick in ((dict(broken=True), True), (dict(hello=dict(ok=False, why='没装好')), True), (dict(dies=True), False), (dict(answer=dict(ok=False, why='X')), False)):
            with self.subTest(plan), patch.object(keep, '_sick', float('-inf')):
                self.plan(**plan)
                self.assertIsNone(keep.hear(b'w', wait=20))
                if 'answer' not in plan:
                    self.until(lambda: keep._line is None)
                self.assertIs(keep.sick(), sick)                                         # 连不上的歇一会儿，别句句干等
                if keep._line:
                    keep._drop(keep._line, '换下一种')
        self.assertIn('Permission denied', self.log())

    def test_slow_load_is_bounded(self):
        self.plan(load=20)
        start = time.monotonic()
        self.assertIsNone(keep.hear(b'w', wait=.3))
        self.assertLess(time.monotonic()-start, 5)
        self.assertIsNotNone(keep._line)                                                 # 接着装，下一句用得上
        self.assertLess(hear.WAIT_S+keep.limit(30)+10, asr.WAIT_S)                         # 都等满了，后面整句也轮得上

    def test_lets_go_when_idle(self):
        with patch.object(keep, 'IDLE_S', .3):
            line = keep.warm()
            self.until(lambda: '太久没用' in self.log())
        self.assertIsNone(keep._line)
        self.assertIsNotNone(line.process.returncode)

    def test_old_code_steps_aside(self):
        """网页带来的版本对不上：自己真的旧了才让位；刚合了新代码、网页还没重启时，新的照常回。"""
        for on_disk, old in (('mine', False), ('new', True)):
            over, (web, link) = threading.Event(), socket.socketpair()
            with web, patch.object(keep, 'VERSION', 'mine'), patch.object(keep, 'version', return_value=on_disk), patch.object(keep, '_over', over):
                web.sendall(b'{"do":"state","version":"web","size":0}\n')
                keep._answer(link)
                self.assertEqual(('old' in json.loads(web.recv(100)), over.is_set()), (old, old))

    def test_leaves_when_not_connected(self):
        for name, value in (('REST_S', .5), ('_over', threading.Event()), ('warm', lambda: None)):
            self.enterContext(patch.object(keep, name, value))
        keep.main()
        self.assertFalse(keep.spot('sock').exists())


class Hear(Base):
    """网页这边：真的起一个常驻进程、走真的本机套接字。"""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(hear, '_started', float('-inf')))
        self.enterContext(patch.object(hear, '_process', None))
        self.keepers = []
        self.enterContext(patch.object(hear.subprocess, 'Popen', side_effect=lambda *args, make=hear.subprocess.Popen, **how: self.keepers.append(make(*args, **how)) or self.keepers[-1]))
        self.addCleanup(self.stop)

    def stop(self):
        for keeper in self.keepers:
            if keeper.poll() is None:
                os.killpg(keeper.pid, signal.SIGKILL)      # 连它起的假 ssh 一起
            keeper.wait(10)

    def test_a_web_restart_does_not_reload(self):
        wav = b'w'*400000
        self.assertEqual(hear.hear(wav, ['总管']), '先停放会话')                             # 头一句顺便叫起来，不丢
        hear._started = float('-inf')                                                    # 网页服务重启：内存里记的全没了
        self.assertTrue(hear.ready())
        self.assertEqual(hear.hear(b'w'*10), '先停放会话')
        self.assertEqual((len(self.keepers), len(self.rows('starts'))), (1, 1))
        self.assertEqual(self.rows('asked'), [[400000, ['总管']], [10, []]])
        self.assertNotEqual(os.getpgid(self.keepers[0].pid), os.getpgid(0))              # 自成一组：系统重启网页服务时按组清，带不走它
        self.assertEqual(keep.spot('sock').stat().st_mode & 0o777, 0o600)
        self.assertNotRegex(self.log(), '停放|总管')

    def test_keeper_gone_comes_back(self):
        hear.hear(b'w')
        os.killpg(self.keepers[0].pid, signal.SIGKILL)                                   # 套接字文件还在，没人听
        self.keepers[0].wait(10)
        hear._started = float('-inf')
        self.assertFalse(hear.ready())
        self.assertEqual(hear.hear(b'w'), '先停放会话')

    def test_new_code_takes_over(self):
        """合了新代码：旧的让位，新的接上，用户那句不丢。"""
        old = f"import {keep.__name__} as k; k.VERSION='old'; k.main()"
        hear.subprocess.Popen([sys.executable, '-c', old], cwd=hear.ROOT, start_new_session=True)       # 演一个跑着旧代码的
        self.until(lambda: self.log().count('装好') == 1)
        self.assertEqual(hear.hear(b'w'), '先停放会话')
        self.assertEqual(self.keepers[0].wait(10), 0)
        self.assertEqual(len(self.keepers), 2)

    def test_crashed_keeper_does_not_hold_up_the_mac(self):
        start = time.monotonic()
        with patch.object(sys, 'executable', '/usr/bin/false'):
            self.assertIsNone(hear.hear(b'w'))
            self.assertFalse(hear.warm())                         # 该让 Mac 备着
        self.assertLess(time.monotonic()-start, 3)
        self.assertEqual(len(self.keepers), 1)                    # 也不反复叫

    def test_cannot_start_the_keeper(self):
        start = time.monotonic()
        with patch.object(hear.subprocess, 'Popen', side_effect=BlockingIOError):
            self.assertIsNone(hear.hear(b'w'))
        self.assertLess(time.monotonic()-start, 3)                                       # 马上让 Mac 听，不干等
        self.assertIn('叫不起常驻的 BlockingIOError', self.log())

    def test_glimpse_only_when_windows_is_ready_and_free(self):
        """用户还在说，先听听看：只为显示，不占着正式那次。"""
        got = io.BytesIO()
        with wave.open(got, 'wb') as out:
            out.setparams((1, 2, 16000, 0, 'NONE', ''))
            out.writeframes(bytes(32000))
        clip = got.getvalue()
        with patch.object(asr, '_commands') as mac:
            self.assertIsNone(asr.glimpse(clip))                 # 没连着：不为它去连
            self.assertEqual(self.keepers, [])
            self.plan(answer=dict(ok=True, text='先停放绘画。'))
            hear.warm()
            self.until(hear.ready)
            self.assertEqual(asr.glimpse(clip, lambda: ['论文']), '先停放会话')
            self.assertEqual(self.rows('asked')[0][1], ['论文'])
            self.assertNotIn('秒录音', self.log())                # 一句话要听好几遍，听成了不记
            self.assertIsNone(asr.glimpse(b'bad'))
            with asr._ASR_LOCK:
                self.assertIsNone(asr.glimpse(clip))             # 正式那次在听：让开
            hear.choose('mac')
            self.assertIsNone(asr.glimpse(clip))
            mac.assert_not_called()
        self.assertFalse(asr._ASR_LOCK.locked())

    def test_too_long_stays_on_the_mac(self):
        self.assertIsNone(hear.hear(b'w'*32000*(hear.LONG_S+1)))
        self.assertEqual(self.keepers, [])

    def test_choice_is_kept(self):
        self.assertEqual(hear.place(), 'windows')                                         # 配了就默认用 Windows
        hear.warm()
        self.until(hear.ready)
        hear.choose('mac')
        self.assertIn('换到 Mac 听', self.log())                                          # 马上把显存还回去
        self.assertEqual(hear.place(), 'mac')
        self.assertIsNone(hear.hear(b'w'))
        self.assertFalse(hear.warm())
        hear._ask(2, do='warm')                                                          # 叫醒它时正好换回 Mac：不再连上去
        self.assertEqual(len(self.rows('starts')), 1)
        hear.choose('windows')
        self.assertEqual(hear.place(), 'windows')
        self.until(hear.ready)
        self.assertEqual(len(self.rows('starts')), 2)
        with patch.dict(os.environ, TOWER_VOICE_HEAR_WINDOWS=''):
            self.assertIsNone(hear.place())
            self.assertFalse(hear.on())

    def test_mac_model_stays_out_of_memory(self):
        with patch.object(asr, '_ready', return_value=True), patch.object(asr, '_ask', return_value='Mac 听的') as ask, patch.object(asr, 'warm') as load, \
             patch.object(asr, '_commands', return_value=([['python', 'worker', 'sense', 'vad']], self.root/'vad')):
            asr.rouse()
            self.assertTrue(asr.sharp())
            self.assertEqual(asr.transcribe(b'clip', '', ['总管']), dict(ok=True, text='先停放会话', sharp=True))
            load.assert_not_called()
            ask.assert_not_called()
            self.plan(broken=True)
            hear._ask(5, do='drop')
            self.assertEqual(asr.transcribe(b'clip')['text'], 'Mac 听的')                   # 这句不丢
            self.until(lambda: not hear.on())
            asr.rouse()
            load.assert_called_once_with()
            self.assertFalse(asr.sharp())


class Serve(unittest.TestCase):
    def run_serve(self, data, recognize, alive=lambda: True):
        sent, notes = [], []
        serve.serve(recognize, alive, io.BytesIO(data), lambda **head: sent.append(head), lambda *words: notes.append(' '.join(map(str, words))))
        return sent, notes

    def ask(self, wav, *names):
        return json.dumps(dict(size=len(wav), names=names)).encode()+b'\n'+wav

    def test_answers_each_clip(self):
        got = []
        sent, notes = self.run_serve(self.ask(b'a\nb', '总管')+self.ask(b'c')+self.ask(b'cut short')[:-3], lambda wav, names: got.append((wav, names)) or '机密的话')
        self.assertEqual(got, [(b'a\nb', ['总管']), (b'c', [])])                            # 没收全的不听
        self.assertEqual(sent, [dict(ok=True, text='机密的话')]*2)
        self.assertNotIn('机密', ' '.join(notes))
        self.assertIn('断开', notes[-1])

    def test_leaves_after_a_long_silence(self):
        """Mac 睡着、断网时连接不一定会断：太久没有话就自己走，还在用就不走。"""
        gone, began = threading.Event(), time.monotonic()
        idle = serve.Idle(.3, gone.set)
        while time.monotonic()-began < .6:
            idle.rest()
            self.assertFalse(gone.wait(.05))
        self.assertTrue(gone.wait(5))
        rests = []
        serve.serve(lambda wav, names: '话', lambda: True, io.BytesIO(self.ask(b'a')*2), lambda **head: None, lambda *words: None, lambda: rests.append(1))
        self.assertEqual(len(rests), 2)

    def test_leaves_when_the_engine_is_gone(self):
        def fail(wav, names):
            raise OSError('x')
        sent, _ = self.run_serve(self.ask(b'a')*3, fail)
        self.assertEqual(sent, [dict(ok=False, why='OSError')]*3)
        sent, notes = self.run_serve(self.ask(b'a')*3, fail, alive=lambda: False)
        self.assertEqual(len(sent), 1)
        self.assertIn('没了', notes[-1])

    def test_careful_drops_made_up_words(self):
        names, second = ['甲甲', '乙乙', '丙丙'], [0]*16000
        for first, again, want in (('打开总管', None, '打开总管'), ('甲甲、乙乙、丙丙', ' 好的 ', '好的'), ('啦啦啦啦'*9, '啦啦啦啦'*9, '')):
            asked = []
            self.assertEqual(sherpa.careful(lambda _, hinted: asked.append(hinted) or (first if hinted else again), second, names), want)
            self.assertEqual(asked, [names] if again is None else [names, None])          # 看着不对才重听，重听不带提示词


if __name__ == '__main__':
    unittest.main()
