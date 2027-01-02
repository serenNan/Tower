"""8792 重启脚本：launchctl / ps / urlopen 全 mock，不真重启。"""
import fcntl
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
_spec = importlib.util.spec_from_file_location('restart_mirror', SCRIPTS / 'restart_mirror.py')
restart_mirror = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(restart_mirror)

OLD, NEW = 4321, 8765


class Resp:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Fake:
    """subprocess.run 假实现：launchctl print 按 pids 依次给 pid，ps 给 etime。"""

    def __init__(self, pids, etime='00:10'):
        self.pids = list(pids)
        self.etime = etime
        self.calls = []
        self.prints = 0

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        if cmd[:2] == ['launchctl', 'print']:
            pid = self.pids[min(self.prints, len(self.pids) - 1)]
            self.prints += 1
            out = f'\tpid = {pid}\n' if pid else '\tstate = waiting\n'
            return subprocess.CompletedProcess(cmd, 0, out, '')
        if cmd[0] == 'ps':
            return subprocess.CompletedProcess(cmd, 0, self.etime + '\n', '')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    def kickstarted(self):
        return [c for c in self.calls if c[:2] == ['launchctl', 'kickstart']]


class RestartMirrorTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.real_repo_root = restart_mirror.repo_root
        self.enterContext(mock.patch.object(restart_mirror, 'repo_root', return_value=self.root))
        self.enterContext(mock.patch.object(restart_mirror.time, 'sleep', side_effect=self.tick_sleep))
        self.now = 1000.0
        self.enterContext(mock.patch.object(restart_mirror.time, 'time', side_effect=self.tick))

    def tick(self):
        self.now += 5
        return self.now

    def tick_sleep(self, seconds):
        self.now += seconds

    def install(self, fake, status=200):
        self.enterContext(mock.patch.object(restart_mirror.subprocess, 'run', side_effect=fake))
        self.enterContext(mock.patch.object(restart_mirror.urllib.request, 'urlopen',
                                            side_effect=lambda *a, **k: Resp(status)))
        return fake

    def lock_path(self):
        path = self.root / '.local/mirror-restart.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def test_lock_held_exits_three_without_touching_service(self):
        for args in ([], ['--queued', str(OLD)], ['--force']):  # 都等一阵，但不许无限等锁
            with self.subTest(args=args):
                fake = self.install(Fake([OLD], etime='01:00:00'))
                with self.lock_path().open('a') as held:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with self.assertRaises(SystemExit) as got, mock.patch('builtins.print') as out:
                        sys.exit(restart_mirror.main(args))
                self.assertEqual(got.exception.code, 3)
                self.assertIn('别人正在重启', out.call_args[0][0])
                self.assertEqual(fake.kickstarted(), [])

    def test_lock_lives_in_main_repo_when_run_from_worktree(self):
        main = self.root / 'main'
        common, worktree = main / '.git', main / '.claude/worktrees/line'
        common.mkdir(parents=True)
        script = worktree / 'skills/central-hub/scripts/restart_mirror.py'
        script.parent.mkdir(parents=True)
        fake = self.install(Fake([OLD], etime='01:00:00'))

        def run(cmd, **kw):
            if cmd[0] == 'git':
                return subprocess.CompletedProcess(cmd, 0, f'{common}\n', '')
            return fake(cmd, **kw)

        with mock.patch.dict(os.environ, {'TOWER_REPO': ''}), \
                mock.patch.object(restart_mirror.subprocess, 'run', side_effect=run), \
                mock.patch.object(restart_mirror, '__file__', str(script)), \
                mock.patch.object(restart_mirror, 'repo_root', self.real_repo_root), \
                mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--dry-run']), 0)
        self.assertTrue((main / '.local/mirror-restart.lock').exists())
        self.assertFalse((self.root / '.local/mirror-restart.lock').exists())

    def test_freshly_restarted_service_waits_then_restarts(self):
        """接连合并时后一条的代码还没加载：攒满时间照样重启，不许跳过还报成功。"""
        fake = self.install(Fake([OLD, NEW], etime='00:42'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 0)
        restart_mirror.time.sleep.assert_any_call(restart_mirror.MIN_ALIVE - 42)
        self.assertEqual(len(fake.kickstarted()), 1)
        self.assertIn(f'已重启 {OLD} -> {NEW}', out.call_args[0][0])

    def test_restart_by_someone_else_during_the_wait_counts(self):
        """等的时候别人已经重启过：那次就加载了本次的代码，不再重启第二遍。"""
        fake = self.install(Fake([NEW], etime='00:42'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 0)
        self.assertEqual(fake.kickstarted(), [])
        self.assertIn(f'已重启 {OLD} -> {NEW}', out.call_args[0][0])

    def test_restart_by_someone_else_still_has_to_be_healthy(self):
        self.install(Fake([NEW], etime='00:42'), status=502)
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 1)
        self.assertIn('重启失败', out.call_args[0][0])

    def test_two_waiters_restart_only_once(self):
        """两个等待者同时醒来：后一个等前一个放锁，见进程已换就不再重启第二遍。"""
        fake = self.install(Fake([NEW], etime='00:42'))
        held = self.lock_path().open('a')
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        polls = []

        def nap(seconds):
            if seconds == 1:  # 在等锁：前一个等待者第 3 秒重启完放锁
                polls.append(fake.prints)
                if len(polls) == 3:
                    fcntl.flock(held, fcntl.LOCK_UN)
            self.now += seconds
        with mock.patch.object(restart_mirror.time, 'sleep', side_effect=nap), mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 0)
        self.assertEqual(polls, [0, 0, 0])  # 拿到锁之前不许去看新进程
        self.assertEqual(fake.kickstarted(), [])
        self.assertIn(f'已重启 {OLD} -> {NEW}', out.call_args[0][0])

    def test_service_gone_after_the_wait_is_started_again(self):
        fake = self.install(Fake([None, NEW], etime='00:42'))
        with mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 0)
        self.assertEqual(len(fake.kickstarted()), 1)

    def test_dry_run_never_waits_for_the_lock(self):
        self.install(Fake([OLD], etime='00:42'))
        with self.lock_path().open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(SystemExit) as got, mock.patch('builtins.print'):
                restart_mirror.main(['--dry-run'])
        self.assertEqual(got.exception.code, 3)
        restart_mirror.time.sleep.assert_not_called()

    def test_lock_is_free_while_waiting(self):
        """攒着的时候不占锁：别人（含 --force）照样能重启。"""
        self.install(Fake([OLD, NEW], etime='00:42'))
        free = []

        def nap(seconds):
            if seconds == restart_mirror.MIN_ALIVE - 42:
                with self.lock_path().open('a') as other:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    free.append(True)
            self.now += seconds
        with mock.patch.object(restart_mirror.time, 'sleep', side_effect=nap), mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 0)
        self.assertEqual(free, [True])

    def test_dry_run_on_fresh_service_does_not_wait(self):
        fake = self.install(Fake([OLD], etime='00:42'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--dry-run']), 0)
        self.assertIn(f'先等 {restart_mirror.MIN_ALIVE - 42} 秒', out.call_args[0][0])
        restart_mirror.time.sleep.assert_not_called()
        self.assertEqual(fake.kickstarted(), [])

    def test_arriving_while_someone_restarts_joins_that_one(self):
        """别人重启到一半时来要重启：等它放锁，进程换了就算数，不报「别人正在重启」让人重来。"""
        fake = self.install(Fake([OLD, NEW], etime='01:00:00'))
        held = self.lock_path().open('a')
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def nap(seconds):
            fcntl.flock(held, fcntl.LOCK_UN)
            self.now += seconds
        with mock.patch.object(restart_mirror.time, 'sleep', side_effect=nap), mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main([]), 0)
        self.assertEqual(fake.kickstarted(), [])
        self.assertIn(f'已重启 {OLD} -> {NEW}', out.call_args[0][0])

    def test_recent_restart_hands_over_to_a_process_of_its_own(self):
        """攒着等的是另起的进程，结果按运行号从日志里等；没排上、没等到都不许报成功。"""
        log = self.lock_path().with_name('mirror-restart.log')
        other = f'x | run=别人的 | from=- | {restart_mirror.DONE}0\n'
        mine = f'x | run={restart_mirror.RUN} | from=- | {restart_mirror.DONE}'
        for sh, line, code, want in ((0, mine + '0', 0, f'已重启 {OLD} -> {NEW}'), (0, mine + '3', 3, '重启没成（退出码 3）'),
                                     (0, '', 1, '没等到结果'), (126, '', 1, '没排上')):
            fake, spawned = Fake([OLD, NEW], etime='00:42'), []

            def run(cmd, **kw):
                if cmd[0] != '/bin/sh':
                    return fake(cmd, **kw)
                spawned.append((cmd, kw))
                log.write_text(f"{other}{line}\n")
                return subprocess.CompletedProcess(cmd, sh)
            with self.subTest(want=want), mock.patch('builtins.print') as out:
                self.install(run)
                self.assertEqual(restart_mirror.main([]), code)
            (cmd, kw), = spawned
            self.assertEqual(cmd[5:], [str(self.root / 'skills/central-hub/scripts/restart_mirror.py'), '--queued', str(OLD)])
            self.assertEqual(kw['env']['TOWER_RESTART_RUN'], restart_mirror.RUN)
            self.assertEqual(fake.kickstarted(), [])
            self.assertIn(want, out.call_args[0][0])

    def test_queued_process_does_not_hang_under_the_command(self):
        """停掉后台任务会顺着进程树杀：排队的那个必须已经挂到别处，不是这条命令的子孙。"""
        script = self.root / 'skills/central-hub/scripts/restart_mirror.py'
        script.parent.mkdir(parents=True)
        seen = self.root / 'ppid'
        script.write_text(f"import os, time\ntime.sleep(0.5)\nopen({str(seen)!r} + '.t', 'w').write(str(os.getppid()))\nos.rename({str(seen)!r} + '.t', {str(seen)!r})\n")
        with mock.patch.object(restart_mirror, 'queued_result', return_value=0), \
                mock.patch.object(restart_mirror, 'service_pid', return_value=NEW), mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.queue(OLD, 5), 0)
        for _ in range(100):
            if seen.exists():
                break
            threading.Event().wait(0.1)
        self.assertEqual(seen.read_text(), '1')

    def test_queued_keeps_the_pid_seen_when_asked(self):
        """排队进程起来之前有人 --force 过：搭那次的，不许把新进程当旧的再攒一轮。"""
        fake = Fake([NEW])

        def run(cmd, **kw):
            if cmd[0] == 'ps':  # 提出时的那个进程已经没了
                return subprocess.CompletedProcess(cmd, 1, '', '')
            return fake(cmd, **kw)
        self.install(run)
        with mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--queued', str(OLD)]), 0)
        self.assertEqual(fake.kickstarted(), [])
        self.assertIn(f'{restart_mirror.DONE}0', (self.root / '.local/mirror-restart.log').read_text())

    def test_broken_service_is_restarted_at_once(self):
        """服务在跑但打不开：多半在等这次的修复，不许再攒；刚起来还没就绪的不算坏。"""
        fake = self.install(Fake([OLD, OLD, NEW], etime='02:00'), status=502)
        with mock.patch.object(restart_mirror, 'queue') as queue, mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main([]), 1)
        queue.assert_not_called()
        self.assertEqual(len(fake.kickstarted()), 1)
        fake = self.install(Fake([OLD], etime='00:20'), status=502)
        with mock.patch.object(restart_mirror, 'queue', return_value=0) as queue, mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main([]), 0)
        queue.assert_called_once()

    def test_arriving_in_the_gap_between_two_processes(self):
        """来的时候旧的刚停、新的没起：之后起来的那个已带上代码，不再重启；早就在跑的（只是没读到）照样重启。"""
        for etime, kicks in (('00:01', 0), ('01:00:00', 1)):
            fake = self.install(Fake([None, OLD, NEW], etime=etime))
            with self.subTest(etime=etime), mock.patch('builtins.print'):
                self.assertEqual(restart_mirror.main([]), 0)
            self.assertEqual(len(fake.kickstarted()), kicks)

    def test_each_step_is_logged_with_one_run_id(self):
        self.lock_path()
        self.install(Fake([OLD, OLD, NEW], etime='01:00:00'))
        with mock.patch.dict(os.environ, {'HERDR_PANE_ID': 'w1:p1'}), mock.patch('builtins.print'), \
                mock.patch.object(restart_mirror.time, 'strftime', return_value='刚才'):
            self.assertEqual(restart_mirror.main([]), 0)
        lines = (self.root / '.local/mirror-restart.log').read_text().splitlines()
        self.assertEqual(lines, [f'刚才 | run={restart_mirror.RUN} | from=w1:p1 | launchctl kickstart 退出码 0', f'刚才 | run={restart_mirror.RUN} | from=w1:p1 | 已重启 {OLD} -> {NEW}'])

    def test_force_restarts_and_waits_for_new_pid(self):
        fake = self.install(Fake([OLD, NEW], etime='00:42'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--force']), 0)
        restart_mirror.time.sleep.assert_not_called()
        self.assertEqual(len(fake.kickstarted()), 1)
        self.assertIn('已重启', out.call_args[0][0])

    def test_timeout_fails_nonzero(self):
        self.install(Fake([OLD], etime='01:00:00'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main([]), 1)
        self.assertIn('重启失败', out.call_args[0][0])

    def test_unhealthy_service_fails_nonzero(self):
        self.install(Fake([OLD, OLD, NEW], etime='01:00:00'), status=502)
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main([]), 1)
        self.assertIn('重启失败', out.call_args[0][0])

    def test_dry_run_prints_plan_and_does_nothing(self):
        fake = self.install(Fake([OLD], etime='01:00:00'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(restart_mirror.main(['--dry-run']), 0)
        self.assertIn('将执行', out.call_args[0][0])
        self.assertEqual(fake.kickstarted(), [])

    def test_etime_formats(self):
        for raw, seconds in (('42', 42), ('01:02', 62), ('01:02:03', 3723), ('2-01:00:00', 176400), ('', None)):
            with self.subTest(raw=raw):
                self.assertEqual(restart_mirror.parse_etime(raw), seconds)

    def test_announces_restart_and_waits_for_active_voice_ack(self):
        """有活跃语音端时，重启前写公告并等 ack（收到立刻放行）；没人连着不额外等。"""
        fake = self.install(Fake([OLD, NEW], etime='01:00:00'))
        with mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--force']), 0)
        notice = self.root / '.local/voice-restarting.json'
        self.assertTrue(notice.is_file())
        restart_mirror.time.sleep.assert_not_called()

        active = self.root / '.local/voice-active'
        active.write_text('')
        os.utime(active, (self.now, self.now))
        ack = self.root / '.local/voice-restarting.ack'

        def fake_warm():
            import json
            rid = json.loads(notice.read_text())['id']
            ack.write_text(rid)

        fake2 = self.install(Fake([OLD, NEW], etime='01:00:00'))
        with mock.patch.object(restart_mirror, 'warm', side_effect=fake_warm), mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--force']), 0)
        self.assertEqual(len(fake2.kickstarted()), 1)
        restart_mirror.time.sleep.assert_not_called()

        ack.unlink()
        os.utime(active, (self.now, self.now))
        fake3 = self.install(Fake([OLD, NEW], etime='01:00:00'))
        with mock.patch.object(restart_mirror, 'warm'), \
                mock.patch.object(restart_mirror.time, 'time', side_effect=lambda: self.now), \
                mock.patch('builtins.print'):
            self.assertEqual(restart_mirror.main(['--force']), 0)
        self.assertEqual(len(fake3.kickstarted()), 1)
        restart_mirror.time.sleep.assert_any_call(0.25)


if __name__ == '__main__':
    unittest.main()
