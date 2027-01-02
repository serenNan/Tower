"""送到 Windows 去的运行端：在本机真的跑起来，看结果、位子、停得干不干净。"""
import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.remote_test import win_lane as lane


class AgentTests(unittest.TestCase):
    """两头都用真代码，只把 ssh 换成在本机起那边的程序（不是 root，跳过降权那几步）。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo, self.far, self.policy = self.root / 'repo', self.root / 'far', self.root / 'policy'
        (self.repo / 'tests').mkdir(parents=True)
        self.policy.mkdir()
        self.mark = self.root / 'pid'
        (self.repo / 'tests/__init__.py').write_text('')
        (self.repo / 'tests/test_good.py').write_text(
            'import unittest\nclass T(unittest.TestCase):\n def test_a(self): pass\n'
            ' @unittest.skip("只在 macOS 上跑")\n def test_b(self): pass\n')
        (self.repo / 'tests/test_bad.py').write_text(
            'import unittest\nclass T(unittest.TestCase):\n def test_a(self): self.fail("红了")\n')
        (self.repo / 'tests/test_slow.py').write_text(
            'import os,time,unittest\nclass T(unittest.TestCase):\n def test_a(self):\n'
            f'  open({str(self.mark)!r},"w").write(str(os.getpid()))\n  time.sleep(60)\n')
        git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']
        for args in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'x']):
            subprocess.run([*git, *args], cwd=self.repo, check=True, capture_output=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.enabled, self.alive, self.percent = True, True, 80
        self.beat_lock = threading.Lock()  # 用例和心跳线程都会写，不排队会抢走对方的临时文件
        self.beat()
        beating = threading.Thread(target=self.keep_beating, daemon=True)
        beating.start()
        self.addCleanup(beating.join)
        self.addCleanup(setattr, self, 'alive', False)
        self.slow = 0  # 正式是 10 秒，这里让快的也按条退，好测
        boot = ('import sys;f=sys.stdin.buffer;s=f.read(int(f.readline())).decode();'
                f's=s.replace("/var/tmp/tower",{str(self.far)!r}).replace("/mnt/d/Tools/AI-Tools/remote_test",{str(self.policy)!r});'
                's=s.replace("SLOW = 10","SLOW = @");'
                'exec(s)')
        self.enterContext(mock.patch.object(lane, '_ssh', lambda command: (
            ['sh', '-c', 'cat "$0"; echo " 9000000000 0"', str(self.policy / 'policy.json')] if command == lane.SWITCH else [sys.executable, '-c', boot.replace('@', str(self.slow))])))

    def beat(self, count=[0]):
        with self.beat_lock:
            count[0] += 1
            fresh = self.policy / 'new'
            fresh.write_text(json.dumps({'enabled': self.enabled, 'heartbeat_seq': count[0], 'cpu_percent': self.percent}))
            fresh.replace(self.policy / 'policy.json')

    def keep_beating(self):
        while self.alive:
            self.beat()
            time.sleep(.2)

    def run_there(self, *names):
        rows = []
        lane._remote(lane.plan(['python3', '-m', 'unittest', *names]), rows.append)
        return {r['targets'][0]: r for r in rows}

    def gone(self, pid):
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(.05)
        return False

    def test_real_answers_and_nothing_left_behind(self):
        (self.repo / 'tests/test_new.py').write_text(
            'import unittest\nclass T(unittest.TestCase):\n def test_a(self): pass\n')
        rows = self.run_there('tests.test_good', 'tests.test_bad', 'tests.test_new')
        good, bad, new = (rows['tests.test_' + n] for n in ('good', 'bad', 'new'))
        self.assertEqual((good['code'], good['ran'], good['skips']), (0, 2, ['只在 macOS 上跑']))
        self.assertEqual(bad['code'], 1)
        self.assertIn('红了', bad['out'])
        self.assertTrue(lane._clean(new), '没提交的新文件也送过去了')
        self.assertEqual(list((self.far / 'runs').iterdir()), [])

    def test_skip_hidden_behind_printed_text_is_still_counted(self):
        (self.repo / 'tests/test_talk.py').write_text(
            'import sys,unittest\nclass T(unittest.TestCase):\n def test_a(self): pass\n'
            ' def test_b(self):\n  sys.stderr.write("说着话")\n  self.skipTest("换\\n行")\n')
        got = self.run_there('tests.test_talk')['tests.test_talk']
        self.assertEqual((got['code'], got['skipped']), (0, 1))
        self.assertFalse(lane._clean(got))

    def test_names_exactly_the_cases_that_did_not_pass(self):
        (self.repo / 'tests/test_mix.py').write_text("""import sys, unittest
class A(unittest.TestCase):
    def test_ok(self): pass
    def test_red(self):
        \"\"\"有说明的\"\"\"
        self.fail('x')
    def test_sub(self):
        for i in range(3):
            with self.subTest(i=i): self.assertEqual(i, 0)
    def test_talks(self):
        \"\"\"也有说明\"\"\"
        print('说着话', file=sys.stderr); self.skipTest('只在 Mac')
    @unittest.expectedFailure
    def test_known(self): self.fail('y')
class B(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise OSError('z')
    def test_never(self): pass
@unittest.skip('整类跳过')
class C(unittest.TestCase):
    def test_c(self): pass
""")
        got = self.run_there('tests.test_mix')['tests.test_mix']
        self.assertIsNotNone(got['left'], got['out'])
        self.assertEqual(sorted(got['left']), ['tests.test_mix.' + n for n in ('A.test_red', 'A.test_sub', 'A.test_talks', 'B', 'C.test_c')], got['out'])

    def test_case_spoiled_by_an_earlier_one_brings_back_the_whole_file(self):
        (self.repo / 'tests/test_dirty.py').write_text(
            'import unittest\nstate = []\nclass T(unittest.TestCase):\n def test_a(self): state.append(1)\n'
            ' def test_b(self): self.assertEqual(state, [])\n')
        got = self.run_there('tests.test_dirty')['tests.test_dirty']
        self.assertEqual((got['code'], got['left']), (1, None))  # test_b 单独跑是绿的，只退它会假绿

    def test_stop_at_first_red_brings_back_the_whole_file(self):
        (self.repo / 'tests/test_two.py').write_text(
            'import unittest\nclass T(unittest.TestCase):\n def test_a(self): self.fail("x")\n def test_b(self): self.fail("y")\n')
        for flag in ('-f', '--failfast'):
            self.assertIsNone(self.run_there(flag, 'tests.test_two')['tests.test_two']['left'])

    def test_quick_file_always_comes_back_whole(self):
        self.assertEqual(self.run_there('tests.test_bad')['tests.test_bad']['left'], ['tests.test_bad.T.test_a'])
        self.slow = 10
        self.assertIsNone(self.run_there('tests.test_bad')['tests.test_bad']['left'])

    def test_unsure_means_the_whole_file(self):
        for body in ('def setUpModule(): raise OSError("x")\nclass T(unittest.TestCase):\n def test_a(self): pass\n',
                     'import os\nclass T(unittest.TestCase):\n def test_a(self): os._exit(1)\n',
                     'import atexit,os\natexit.register(os._exit, 1)\nclass T(unittest.TestCase):\n def test_a(self): self.skipTest("x")\n',
                     'class T(unittest.TestCase):\n @unittest.expectedFailure\n def test_a(self): pass\n',
                     'class T(unittest.TestCase):\n def test_a(self):\n  print("FAIL: test_z (tests.test_odd.T.test_z)")\n  self.fail("x")\n'):
            (self.repo / 'tests/test_odd.py').write_text('import unittest\n' + body)
            got = self.run_there('tests.test_odd')['tests.test_odd']
            self.assertIsNone(got['left'], got['out'])

    def test_browser_is_offered_when_installed(self):
        (self.repo / 'tests/test_home.py').write_text(
            'import os,unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n def test_a(self):\n'
            '  self.assertEqual(sorted(str(p.relative_to(Path.home())) for p in Path.home().rglob("*")), WANT)\n')
        source = (self.repo / 'tests/test_home.py').read_text()
        linked = ['.fonts', '.npm', '.npm/_npx', 'Library', 'Library/Caches', 'Library/Caches/ms-playwright']
        there = self.root / 'far-browser/home'
        for version, want in ((0, []), (7, []), (8, linked)):  # 没装、本机是 7 那边是 8、同版
            if version:
                (there / 'Library/Caches/ms-playwright/chromium_headless_shell-8').mkdir(parents=True, exist_ok=True)
            self.enterContext(mock.patch.object(lane, '_browser', return_value=version))
            (self.repo / 'tests/test_home.py').write_text(source.replace('WANT', repr(want)))
            got = self.run_there('tests.test_home')['tests.test_home']
            self.assertEqual(got['code'], 0, got['out'])

    def test_panel_limit_decides_shared_seats(self):
        spec = importlib.util.spec_from_file_location('win_agent', Path(lane.__file__).with_name('agent.py'))
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        folder = os.open(self.policy, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        for percent, want in ((80, 5), (20, 0), (100, 6)):
            self.percent = percent
            self.beat()
            with mock.patch.object(agent.os, 'cpu_count', return_value=8):
                agent.switch(folder)
            self.assertEqual(agent.seats[0], want, percent)

    def test_full_house_still_leaves_each_run_one_seat(self):
        (self.far / 'slots').mkdir(parents=True)
        held = [os.open(self.far / 'slots' / str(n), os.O_RDWR | os.O_CREAT) for n in range(6)]
        for fd in held:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.addCleanup(os.close, fd)
        self.assertEqual(len(self.run_there('tests.test_good', 'tests.test_bad')), 2)

    def test_switch_turned_off_stops_the_running_test(self):
        def turn_off():
            while not self.mark.exists():
                time.sleep(.05)
            self.enabled = False
        threading.Thread(target=turn_off, daemon=True).start()
        with self.assertRaisesRegex(lane.SwitchedOff, '分担开关已关'):
            self.run_there('tests.test_slow')
        self.assertTrue(self.gone(int(self.mark.read_text())))
        self.assertEqual(list((self.far / 'runs').iterdir()), [])

    def test_mac_side_leaving_stops_the_running_test(self):
        real = lane.Link.next

        def leave(link, wait):
            if link.__dict__.setdefault('seen', 0):
                while not self.mark.exists() or not self.mark.read_text():
                    time.sleep(.05)
                link.child.stdin.close()
                raise KeyboardInterrupt
            link.seen = 1
            return real(link, wait)
        with mock.patch.object(lane.Link, 'next', leave), \
                mock.patch.object(lane.Link, 'close', lambda link: self.addCleanup(link.child.wait)), \
                self.assertRaises(KeyboardInterrupt):
            self.run_there('tests.test_slow')
        self.assertTrue(self.gone(int(self.mark.read_text())))

    def test_window_without_heartbeat_is_not_ready(self):
        self.alive = False
        time.sleep(.5)
        with self.assertRaisesRegex(lane.Unavailable, '分担窗口没在跑') as caught:
            self.run_there('tests.test_good')
        self.assertNotIsInstance(caught.exception, lane.SwitchedOff)


if __name__ == '__main__':
    unittest.main()
