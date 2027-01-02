"""Windows 念字常驻进程守着的长连接：真的起进程、走真的管道，只把 ssh 换成照单回话的假货。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import voice_windows_keep as windows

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
out = sys.stdout.buffer
out.write(json.dumps(dict(ok=True, ready=True, marks=plan.get('marks', {{}}))).encode()+b'\\n'); out.flush()
for line in sys.stdin:
    with open(root/'asked', 'a') as got:
        got.write(line)
    text = json.loads(line)['text']
    if text == '卡住':
        time.sleep(60)
    if text == '很慢':
        time.sleep(1.5)
    if text == '断了':
        out.close(); time.sleep(.2); os._exit(1)
    if text == '念不出':
        out.write(b'{{"ok":false,"why":"X"}}\\n'); out.flush(); continue
    sound = text.encode()*20000
    out.write(json.dumps(dict(ok=True, size=len(sound))).encode()+b'\\n'+sound); out.flush()
'''


class Windows(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ssh = self.root/'ssh'
        ssh.write_text(SSH.format(python=sys.executable))
        ssh.chmod(0o755)
        self.plan()
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root), TOWER_VOICE_WINDOWS=r'pc D:\念\run.exe D:\念\声音',
                                     PATH=f'{self.root}:{os.environ["PATH"]}'))
        for name, value in (('_line', None), ('_sick', float('-inf'))):
            self.enterContext(patch.object(windows, name, value))
        self.lines = []
        self.enterContext(patch.object(windows, '_Line', side_effect=lambda *args, make=windows._Line: self.lines.append(make(*args)) or self.lines[-1]))
        self.addCleanup(self.stop)

    def stop(self):
        for line in self.lines:
            windows._drop(line, '测试收尾')
            line.watcher.join(10)                # 等它写完日志再删临时目录

    def plan(self, **plan):
        (self.root/'plan').write_text(json.dumps(plan))

    def log(self):
        return (self.root/'voice-assistant.log').read_text().splitlines()

    def rows(self, name):
        path = self.root/name
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def until(self, check, seconds=30):
        end = time.monotonic()+seconds
        while not check():
            self.assertLess(time.monotonic(), end, '等太久')
            time.sleep(.02)

    def start(self, voice='xiaohei'):
        self.until(lambda: windows.warm(voice))

    def test_says_over_one_connection(self):
        self.start()
        self.assertEqual(windows.say('xiaohei', '你好'), '你好'.encode()*20000)          # 比管道一次能装的大得多
        self.assertEqual(windows.say('xiaobai', '再见', pace=15, loud=-25), '再见'.encode()*20000)
        self.assertEqual(self.rows('asked'), [dict(voice='xiaohei', text='你好', pace=1.1, gain=1.0),
                                              dict(voice='xiaobai', text='再见', pace=1.25, gain=.75)])
        (args,) = self.rows('starts')                                                    # 换声音不重连
        self.assertEqual(args[-2:], ['pc', r'D:\念\run.exe D:\念\声音 xiaohei'])
        self.assertIn('BatchMode=yes', args)
        log = self.log()
        self.assertNotRegex('\n'.join(log), '你好|再见')
        self.assertRegex(log[0], '连接 pc ')
        self.assertRegex(log[1], '装好')
        self.assertEqual(log[0].split()[2], log[1].split()[2])                            # 同一个运行号，串得起来

    def test_never_waits_for_loading(self):
        self.plan(load=20)
        start = time.monotonic()
        self.assertIsNone(windows.say('xiaohei', '你好'))
        self.assertIsNone(windows.say('xiaohei', '你好'))
        self.assertLess(time.monotonic()-start, 10)
        self.until(lambda: self.rows('starts'))
        self.assertEqual(len(self.rows('starts')), 1)

    def test_rests_after_failing_to_start(self):
        self.plan(broken=True)
        windows.warm('xiaohei')
        self.until(lambda: windows._line is None)
        self.lines[0].watcher.join(10)
        self.assertRegex(self.log()[-1], r'没装好 EOFError.* Permission denied \(publickey\)\. rc= 255$')
        self.plan()
        self.assertFalse(windows.warm('xiaohei'))
        self.assertIsNone(windows._line)                                                 # 歇一会儿，不每句都重连
        with patch.object(windows, 'SICK_S', 0):
            self.start()

    def test_broken_line_comes_back_at_once(self):
        self.start()
        process = windows._line.process
        self.assertIsNone(windows.say('xiaohei', '断了'))
        self.assertIsNotNone(process.returncode)
        self.assertIsNone(windows._line)
        self.assertRegex(self.log()[-1], r'EOFError rc= 1$')
        self.start()

    def test_slow_sentence_does_not_cost_a_restart(self):
        self.start()
        line = windows._line
        with patch.object(windows, 'SAY_S', .3):
            self.assertIsNone(windows.say('xiaohei', '很慢'))                              # 这句换别人念
            self.assertFalse(windows.warm('xiaohei'))                                    # 还没念完：先备着别人的
            start = time.monotonic()
            self.assertIsNone(windows.say('xiaohei', '下一句'))                            # 不干等
            self.assertLess(time.monotonic()-start, 1)
        self.until(lambda: windows.say('xiaohei', '好') == '好'.encode()*20000)            # 念完了接着用，拿到的不是上一句
        self.assertIs(windows._line, line)
        self.assertEqual(len(self.rows('starts')), 1)
        self.assertRegex('\n'.join(self.log()), '等不及了 xiaohei 2 字[\\s\\S]*晚了 .*才念完')

    def test_gives_up_on_a_stuck_line(self):
        self.start()
        with patch.object(windows, 'SAY_S', .3):
            windows.say('xiaohei', '卡住')
        with patch.object(windows, 'STUCK_S', 0):
            self.assertIsNone(windows.say('xiaohei', '好'))
        self.assertIsNone(windows._line)
        self.assertRegex(self.log()[-1], r'TimeoutError rc= 主动断开$')
        self.assertFalse(windows.warm('xiaohei'))
        self.assertIsNone(windows._line)                                                 # 卡死的先歇着，别叠着起好几个

    def test_sound_survives_a_full_disk(self):
        self.start()
        with patch.object(windows, 'place', return_value=self.root/'没有'/'这里'):
            self.assertTrue(windows.say('xiaohei', '好'))

    def test_dead_line_is_cleaned_up_before_the_next(self):
        self.start()
        line = self.lines[0]
        line.process.kill()
        line.process.wait()
        self.assertFalse(windows.warm('xiaohei'))                                        # 看守还没醒，先收拾旧的再连新的
        self.assertTrue(line.process.stdout.closed)
        self.assertRegex('\n'.join(self.log()), '断开：那头没了 rc= -9')
        self.assertIsNot(windows._line, line)
        self.start()

    def test_one_failed_sentence_keeps_the_line(self):
        self.start()
        line = windows._line
        self.assertIsNone(windows.say('xiaohei', '念不出'))
        self.assertRegex(self.log()[-1], r'没念成 X rc= -1$')
        self.assertIs(windows._line, line)
        self.assertTrue(windows.say('xiaohei', '好'))

    def test_lets_go_when_idle(self):
        self.start()
        process = windows._line.process
        with patch.object(windows, 'IDLE_S', 0):
            self.until(lambda: windows._line is None)
        self.until(lambda: process.returncode is not None)

    def test_state(self):
        self.plan(load=.5)
        self.assertEqual(windows.state(), 'off')
        windows.warm('xiaohei')
        self.assertEqual(windows.state(), 'loading')
        self.until(lambda: windows.state() == 'ready')
        windows._line.process.kill()
        windows._line.process.wait()
        self.assertEqual(windows.state(), 'off')

    def test_not_set_up(self):
        for value in ('', 'pc'):
            with patch.dict(os.environ, TOWER_VOICE_WINDOWS=value):
                self.assertFalse(windows.warm('xiaohei'))
        self.assertEqual(self.rows('starts'), [])
