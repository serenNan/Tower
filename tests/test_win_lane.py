"""个人会话的测试先送 Windows：哪些送、什么算过、出岔子怎么回本机。不连真的 Windows。"""
import contextlib
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.coordination import heavy_gate as gate
from tower_plugins.remote_test import win_lane as lane
from tower_plugins.remote_test.win_lane import door


def row(target, code=0, ran=3, skips=(), out='OK'):
    return dict(targets=[target], code=code, ran=ran, skips=list(skips), skipped=len(skips), seconds=1, out=out)


class PlanTests(unittest.TestCase):
    def test_targets_are_grouped_by_module(self):
        todo = lane.plan('python3 -W ignore -m unittest -q tests.test_a.C.x tests/test_b.py tests.test_a.C.y'.split())
        self.assertEqual(todo.jobs, [['tests.test_a.C.x', 'tests.test_a.C.y'], ['tests.test_b']])
        self.assertEqual((todo.python, todo.flags), (['-W', 'ignore'], ['-q']))

    def test_only_what_failed_is_asked_again(self):
        todo = lane.plan('/opt/bin/python3.14 -W ignore -m unittest -q tests.test_a.C.x tests.test_b'.split())
        self.assertEqual(todo.again(['tests.test_a'], {}),
                         '/opt/bin/python3.14 -W ignore -m unittest -q tests.test_a.C.x'.split())

    def test_whole_suite_becomes_one_job_per_module(self):
        with mock.patch.object(lane, '_modules', return_value=['tests.test_a', 'tests.test_b']) as found:
            todo = lane.plan('python3 tests/run_all.py park -j 2 --timeout 600'.split())
        found.assert_called_once_with(['park'])
        self.assertEqual((todo.jobs, todo.timeout), ([['tests.test_a'], ['tests.test_b']], 600))
        self.assertEqual(todo.env, {'TOWER_TEST_SKIP_HEAVY': '1'})
        self.assertEqual(todo.again(['tests.test_b'], {'tests.test_b': ['tests.test_b.T.test_x']}), 'python3 tests/run_all.py --timeout 600 tests.test_b'.split())

    def test_what_it_cannot_read_stays_here(self):
        for command in ('pytest tests/test_a.py', 'python3 -m pytest tests/test_a.py', 'node a.mjs', 'bash x.sh',
                        'python3 run.py', 'python3 -m unittest', 'python3 -m unittest -k one tests.test_a',
                        'python3 -m unittest other.test_a', 'python3 tests/run_all.py --with-heavy',
                        'python3 -m unittest tests.tools.x', 'env A=1 python3 -m unittest tests.test_a', 'python3'):
            self.assertIsNone(lane.plan(command.split()), command)


class PackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name, 'repo')
        self.repo.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        for key in ('NAME', 'EMAIL'):
            for who in ('AUTHOR', 'COMMITTER'):
                self.enterContext(mock.patch.dict(os.environ, {f'GIT_{who}_{key}': 't'}))
        self.git('init', '-q')
        Path('kept.py').write_text('one\n')
        Path('gone.py').write_text('bye\n')
        Path('.gitignore').write_text('secret/\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'x')

    def git(self, *args, **kw):
        return subprocess.run(['git', *args], check=True, capture_output=True, **kw).stdout

    def arrive(self, known=()):
        """在另一处按那边的做法收下这个包，返回里面的文件。"""
        far = self.tmp.name + '/far.git'
        if not Path(far).exists():
            subprocess.run(['git', 'init', '-q', '--bare', far], check=True)
        commit, head, data = lane.pack(list(known))
        subprocess.run(['git', '--git-dir', far, 'index-pack', '--stdin', '--fix-thin'], input=data, check=True,
                       capture_output=True)
        names = subprocess.run(['git', '--git-dir', far, 'ls-tree', '-r', '--name-only', commit], check=True,
                               capture_output=True, text=True).stdout.split()
        read = lambda n: subprocess.run(['git', '--git-dir', far, 'show', f'{commit}:{n}'], check=True,
                                        capture_output=True, text=True, errors='replace').stdout
        return head, {n: read(n) for n in names}, len(data)

    def test_uncommitted_new_and_deleted_all_travel(self):
        Path('kept.py').write_text('two\n')
        Path('gone.py').unlink()
        Path('new.py').write_text('hi\n')
        Path('secret').mkdir()
        Path('secret/a').write_text('no\n')
        before = self.git('status', '--porcelain'), self.git('count-objects', '-v')
        _, files, _ = self.arrive()
        self.assertEqual(files, {'.gitignore': 'secret/\n', 'kept.py': 'two\n', 'new.py': 'hi\n'})
        self.assertEqual((self.git('status', '--porcelain'), self.git('count-objects', '-v')), before, '不动仓库')

    def test_second_time_sends_only_the_change(self):
        Path('big.bin').write_bytes(os.urandom(200_000))
        self.git('add', '-A')
        self.git('commit', '-qm', 'big')
        head, _, first = self.arrive()
        Path('kept.py').write_text('three\n')
        _, files, second = self.arrive([head, '0' * 40])  # 那边还留着这里没有的提交，跳过它
        self.assertEqual(files['kept.py'], 'three\n')
        self.assertGreater(first, 200_000)
        self.assertLess(second, 5_000)
        with mock.patch.object(lane, 'MAX_PACK', 100_000), self.assertRaisesRegex(ValueError, '太大'):
            lane.pack([])

    def test_file_named_like_a_secret_is_never_sent(self):
        for name in ('.env', 'api_token.txt'):
            Path(name).write_text('KEY=1\n')
            for staged in (False, True):
                if staged:
                    self.git('add', name)
                with self.assertRaises(ValueError, msg=(name, staged)):
                    lane.pack([])
            self.git('rm', '-qf', name)


class OffloadTests(unittest.TestCase):
    ARGV = 'python3 -m unittest tests.test_a tests.test_b'.split()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.away = Path(tmp.name, 'sub/away')
        self.enterContext(mock.patch.dict(os.environ, TOWER_TEST_WHERE='', TOWER_WIN_AWAY=str(self.away)))
        self.enterContext(mock.patch.object(lane, '_is_tower', return_value=True))
        self.enterContext(mock.patch.object(lane.sys, 'platform', 'darwin'))
        self.said, self.logged, self.asked = [], [], 0

    def go(self, rows=(), trouble=None, argv=None, hub='personal', urgent=False):
        def remote(todo, each):
            self.asked += 1
            for r in rows:
                each(r)
            if trouble:
                raise trouble
        with mock.patch.object(lane, '_remote', remote):
            return lane.offload(argv or self.ARGV, hub=hub, urgent=urgent, log=self.logged.append, say=self.said.append)

    def test_all_green_needs_nothing_here(self):
        self.assertEqual(self.go([row('tests.test_a'), row('tests.test_b')]), (None, {}))
        self.assertIn('Windows 上过了 2 份 6 条', self.said[-1])

    def test_red_or_skipped_or_empty_is_checked_here(self):
        for bad in (row('tests.test_b', code=1), row('tests.test_b', skips=['只在 macOS 上跑']),
                    row('tests.test_b', ran=0), row('tests.test_b', code=124)):
            left, _ = self.go([row('tests.test_a'), bad])
            self.assertEqual(left, 'python3 -m unittest tests.test_b'.split())

    def test_browser_version_is_the_newest_one_here(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home):
            self.assertEqual(lane._browser(), 0)
            for name in ('chromium_headless_shell-999', 'chromium_headless_shell-1234', 'chromium-5000', 'chromium_headless_shell-x'):
                (Path(home) / 'Library/Caches/ms-playwright' / name).mkdir(parents=True)
            self.assertEqual(lane._browser(), 1234)

    def test_only_the_cases_that_did_not_pass_come_back(self):
        left, _ = self.go([row('tests.test_a'), dict(row('tests.test_b', code=1), left=['tests.test_b.T.test_x'])])
        self.assertEqual(left, 'python3 -m unittest tests.test_b.T.test_x'.split())

    def test_skip_that_could_not_be_read_is_checked_here(self):
        left, _ = self.go([row('tests.test_a'), dict(row('tests.test_b'), skipped=1)])
        self.assertEqual(left, 'python3 -m unittest tests.test_b'.split())

    def test_agreed_browser_skip_counts_as_green(self):
        self.assertEqual(self.go([row('tests.test_a', skips=['TOWER_TEST_SKIP_HEAVY=1：跳过真 Chrome']),
                                  row('tests.test_b')])[0], None)

    def test_broken_halfway_keeps_what_passed(self):
        left, _ = self.go([row('tests.test_a')], lane.Unavailable('分担开关已关'))
        self.assertEqual(left, 'python3 -m unittest tests.test_b'.split())
        self.assertIn('分担开关已关', self.said[-1])
        self.assertFalse(self.away.exists())

    def test_unreachable_runs_here_and_is_not_asked_again_at_once(self):
        self.assertEqual(self.go(trouble=lane.Unavailable('连不上 Windows')), (self.ARGV, {}))
        self.assertEqual(self.go([row('tests.test_a'), row('tests.test_b')]), (self.ARGV, {}))
        self.assertEqual(self.asked, 1)
        os.utime(self.away, (time.time() - lane.AWAY - 1,) * 2)
        self.assertEqual(self.go([row('tests.test_a'), row('tests.test_b')]), (None, {}))

    def test_switch_off_is_asked_again_next_time(self):
        """用户刚打开分担，下一份就该送过去。"""
        for why in (lane.SwitchedOff('分担开关没开'), door.TooFull('Windows 只剩 0.5G 内存')):
            self.assertEqual(self.go(trouble=why), (self.ARGV, {}))
            self.assertIn(str(why), self.said[-1])
            self.assertEqual(self.go([row('tests.test_a'), row('tests.test_b')]), (None, {}))

    def test_own_mistake_does_not_block_other_sessions(self):
        self.assertEqual(self.go(trouble=ValueError('未跟踪文件不能同步')), (self.ARGV, {}))
        self.assertIn('未跟踪文件不能同步', self.logged[-1])
        self.assertFalse(self.away.exists())

    def test_work_urgent_and_opted_out_stay_here(self):
        self.go(hub='work')
        self.go(urgent=True)
        with mock.patch.dict(os.environ, TOWER_TEST_WHERE='mac'):
            self.go()
        with mock.patch.object(lane, '_is_tower', return_value=False):
            self.go()
        self.go(argv=['node', 'x.mjs'])
        self.assertEqual((self.asked, self.said), (0, []))


class LinkTests(unittest.TestCase):
    """用本机的假 ssh 走一遍真的管道。"""

    def setUp(self):
        self.todo = lane.plan('python3 -m unittest -v tests.test_a'.split())
        self.rows = []

    def remote(self, script, switch='{"enabled": true} 9000000000 0', pack=True):
        def ssh(command):
            return ([sys.executable, '-c', f'print({switch!r})'] if command == lane.SWITCH
                    else [sys.executable, '-c', 'import sys,json\nf=sys.stdin.buffer\nf.read(int(f.readline()))\n'
                          'def say(**r): print(json.dumps({"tower":1,**r}),flush=True)\n' + script])
        packed = mock.patch.object(lane, 'pack', return_value=('c', 'h', b'PACK')) if pack else contextlib.nullcontext()
        with mock.patch.object(lane, '_ssh', ssh), packed:
            lane._remote(self.todo, self.rows.append)

    def test_order_and_answers(self):
        self.remote('print("wsl: 提示")\nsay(ready=True,bases=[])\no=json.loads(f.readline())\n'
                    'say(got=o,data=f.read(o["pack"]).decode())\nsay(end=True)')
        self.assertEqual(self.rows[0]['data'], 'PACK')
        self.assertEqual(self.rows[0]['got']['jobs'], [['tests.test_a']])
        self.assertEqual(self.rows[0]['got']['flags'], [])  # -v 那边本来就带

    def test_reasons_it_gives_up(self):
        ready = 'say(ready=True,bases=[])\n'
        for script, why in ((ready + 'f.readline()\nsay(stopped="分担开关已关",off=True)', '分担开关已关'),
                            (ready + 'f.readline()\nsay(stopped="窗口没心跳",off=False)', '窗口没心跳'),
                            ('say(ready=False,off=True,bases=[])', '分担开关已关'),
                            (ready + 'f.readline()\nprint("坏了")', '连接断了：坏了'),
                            ('say(ready=False,bases=[])', '分担窗口没在跑')):
            with self.assertRaisesRegex(lane.Unavailable, why) as caught:
                self.remote(script)
            self.assertEqual(isinstance(caught.exception, lane.SwitchedOff), why == '分担开关已关')
        with mock.patch.object(lane, 'WAKE', .2), self.assertRaisesRegex(lane.Unavailable, '没动静'):
            self.remote('import time;f.read();time.sleep(.1)')

    def test_other_side_that_stops_reading_is_cut_off(self):
        with mock.patch.object(lane, 'SEND', .5), self.assertRaisesRegex(lane.Unavailable, '没送过去'):
            with mock.patch.object(lane, 'pack', return_value=('c', 'h', b'x' * 5_000_000)):
                self.remote('say(ready=True,bases=[])\nimport time;time.sleep(20)', pack=False)

    def test_switch_off_never_wakes_the_other_side(self):
        with mock.patch.object(lane, 'Link') as link, self.assertRaisesRegex(lane.SwitchedOff, '开关没开'):
            self.remote('', '{"enabled": false}')
        link.assert_not_called()

    def test_short_of_memory_stays_here_without_waking_the_other_side(self):
        for free, linux, jobs, sent in ((3.1, 0, 1, True), (2.9, 0, 1, False), (3.1, .5, 1, False),
                                        (4.4, 0, 2, False), (4.6, 0, 2, True), (4.4, 0, 9, False), (4.6, 0, 9, True),
                                        (1.1, 2, 1, False), (2.4, 2, 1, False),  # 别的会话正用着，它还会涨到 4G
                                        (2.6, 2, 1, True), (1.1, 3.5, 9, True),  # 就算涨满也够
                                        (.9, 3.7, 1, False)):  # 眼下真没空了
            with self.subTest(free=free, linux=linux, jobs=jobs):
                self.todo = self.todo._replace(jobs=[[f'tests.test_{n}'] for n in range(jobs)])
                with mock.patch.object(lane, 'Link', side_effect=lane.Unavailable('到这步算送了')) as link, \
                        self.assertRaises(lane.Unavailable) as caught:
                    self.remote('', '{"enabled":true}\r\n %d %d\r\n' % (free * 1024 ** 3, linux * 1024 ** 3))
                self.assertEqual((link.called, isinstance(caught.exception, door.TooFull)), (sent, not sent))
        self.assertIn('只剩 0.9G', str(caught.exception))

    def test_unreadable_answers_say_what_is_missing(self):
        on, off = '{"enabled": true}', '{"enabled": false}'
        for said, then, why, kind in ((on, '', '还剩多少内存', lane.Unavailable), (on + ' boom', '', '还剩多少内存', lane.Unavailable),
                                      (on + ' 0 0', '', '还剩多少内存', lane.Unavailable), ('', '', '读不到分担开关', lane.Unavailable),
                                      ('[1] 5 5', '', '读不到分担开关', lane.Unavailable), ('', 'sys.exit(255)', '连不上', lane.Unavailable),
                                      ('', 'time.sleep(9)', '连不上', lane.Unavailable), (on, 'time.sleep(9)', '还剩多少内存', lane.Unavailable),
                                      (off, 'time.sleep(9)', '开关没开', lane.SwitchedOff)):
            with self.subTest(said=said, then=then), mock.patch.object(door, 'CONNECT', .5), \
                    self.assertRaisesRegex(lane.Unavailable, why) as caught:
                door.look([sys.executable, '-c', f'import sys,time;print({said!r},flush=True);{then}'], 1)
            self.assertIs(type(caught.exception), kind)


class GateTests(unittest.TestCase):
    def main(self, argv, answer):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, TOWER_TEST_LOG=tmp + '/log', TOWER_TEST_HUB='personal'), \
                mock.patch.object(lane, 'offload', return_value=answer) as offload, \
                mock.patch.object(gate, 'acquire', return_value={}) as acquire, \
                mock.patch.object(gate, '_launch', return_value=3) as launch:
            code = gate.main(argv)
        return code, offload.called, launch.call_args and launch.call_args.args[0], acquire.called

    def test_green_there_takes_no_seat_here(self):
        self.assertEqual(self.main(['--', 'python3', 'x'], (None, {})), (0, True, None, False))

    def test_leftover_queues_here(self):
        self.assertEqual(self.main(['python3', 'x'], (['python3', 'y'], {})), (3, True, ['python3', 'y'], True))

    def test_mac_and_solo_never_leave(self):
        for flags in (['--mac'], ['--solo'], ['--solo', '--mac'], ['--mac', '--solo']):
            self.assertEqual(self.main([*flags, '--', 'python3', 'x'], (None, {})), (3, False, ['python3', 'x'], True))


if __name__ == '__main__':
    unittest.main()
