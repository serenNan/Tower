"""面板重启文件监视服务：授权脚本真跑一遍（写到临时目录），其余全 mock，不弹密码框、不碰真服务。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.machine import mirror_perf_actions as act
from tower_plugins.machine import mirror_perf_fsevents as fsevents

G, M = 1024 ** 3, 1024 ** 2
DENIED, OK = (1, 'sudo: a password is required'), (0, '')


def done(rc, err='', out=''):
    return subprocess.CompletedProcess([], rc, out, err)


class RestartTests(unittest.TestCase):
    def click(self, sudo, ask=None, pids=((30,), (31,)), left=None):
        """sudo：每次执行的结果；ask：密码框的结果，None 表示不该弹；pids：停之前、停之后的进程号。"""
        sudo, killed, self.ran, self.log = list(sudo), [], [], []

        def run(argv, **kw):
            self.ran.append(argv)
            if argv[0] == '/usr/bin/sudo':
                rc, err = sudo.pop(0)
                killed.extend([1] if rc == 0 else [])
                return done(rc, err)
            self.assertEqual(argv[0], '/usr/bin/osascript')
            self.assertIsNotNone(ask, '不该弹密码框')
            if isinstance(ask, Exception):
                raise ask
            return done(*ask)

        with mock.patch.object(fsevents.subprocess, 'run', side_effect=run), \
             mock.patch.object(fsevents, '_pids', side_effect=lambda: list(pids[1] if killed else pids[0])), \
             mock.patch.object(fsevents, '_memory', side_effect=lambda got: 4 * G if got == [30] else 60 * M), \
             mock.patch.object(fsevents.verify, 'wait_gone', return_value=left or {}), \
             mock.patch.object(fsevents.smart_actions.time, 'sleep'), \
             mock.patch.object(fsevents.smart_actions, 'settled', side_effect=lambda mains, limit=10: mains()), \
             mock.patch.object(act, '_log', side_effect=lambda run_id, msg: self.log.append(msg)), \
             mock.patch.object(act, '_trigger_refresh'):
            code, body = act.post({'action': 'fseventsd'})
        return code, json.loads(body)

    def programs(self):
        return [Path(argv[0]).name for argv in self.ran]

    def test_authorized_click_restarts_without_asking(self):
        code, got = self.click([OK])
        self.assertEqual((code, got['message']), (200, '文件监视服务 4.0G → 60M（刚启动，用着会涨一些）'))
        self.assertEqual(self.ran, [['/usr/bin/sudo', '-n', '/usr/bin/killall', '-TERM', 'fseventsd']])

    def test_first_click_asks_once_then_restarts(self):
        code, got = self.click([DENIED, OK], ask=(0,))
        self.assertEqual((code, got['ok'], self.programs()), (200, True, ['sudo', 'osascript', 'sudo']))
        self.assertIn('with administrator privileges', self.ran[1][2])

    def test_cancel_timeout_and_refusal_change_nothing(self):
        for ask, want in (((1, 'execution error: 用户已取消。 (-128)'), '取消'), ((1, 'execution error: (-60007)'), '没拿到授权'),
                          (subprocess.TimeoutExpired('osascript', 60), '太久')):
            with self.subTest(want):
                code, got = self.click([DENIED], ask=ask)
                self.assertEqual((code, got['ok'], self.programs()), (409, False, ['sudo', 'osascript']))
                self.assertIn(want, got['error'])
                self.assertTrue(any(line.startswith('FSEVENTS_AUTH') for line in self.log))

    def test_failures_are_not_reported_as_done(self):
        for kw, want in (({'sudo': [DENIED, DENIED], 'ask': (0,)}, '授权没生效'), ({'sudo': [OK], 'left': {30: 'U'}}, '没退出'),
                         ({'sudo': [OK], 'pids': ((30,), ())}, '没看到重新打开')):
            with self.subTest(want):
                code, got = self.click(**kw)
                self.assertEqual((code, got['ok']), (500, False))
                self.assertIn(want, got['error'])

    def test_second_click_while_waiting_for_password_is_refused(self):
        with fsevents._asking:
            code, got = self.click([])
        self.assertEqual((code, got['ok'], self.ran), (409, False, []))
        self.assertEqual(self.click([OK])[0], 200)  # 锁放开后照常

    def test_only_the_system_daemon_counts(self):
        out = f'  30     0 {fsevents.DAEMON}\n  31   501 {fsevents.DAEMON}\n  32     0 /tmp/fseventsd\n'
        with mock.patch.object(fsevents.subprocess, 'run', return_value=done(0, out=out)):
            self.assertEqual(fsevents._pids(), [30])


@unittest.skipUnless(os.path.exists('/usr/sbin/visudo'), '需要 visudo')
class RuleTests(unittest.TestCase):
    def install(self, folder, script):
        return subprocess.run(['/bin/sh', '-c', script], capture_output=True, text=True, cwd=folder)

    def test_script_installs_one_exact_command_and_leaves_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(2):  # 重复授权只是覆盖
                res = self.install(folder, fsevents.install_script('someone', folder))
                self.assertEqual((res.returncode, res.stderr), (0, ''))
            path = Path(folder, fsevents.RULE_NAME)
            self.assertEqual(os.listdir(folder), [fsevents.RULE_NAME])
            self.assertEqual(path.stat().st_mode & 0o777, 0o440)
            self.assertEqual(path.read_text(), 'someone ALL=(root) NOPASSWD: /usr/bin/killall -TERM fseventsd\n')
            with mock.patch.object(fsevents, 'RULE_DIR', folder):
                self.assertTrue(fsevents.authorized())

    @unittest.skipUnless(os.path.exists('/usr/bin/osacompile'), '需要 osacompile')
    def test_password_dialog_statement_compiles(self):
        """只编译不执行：引号转义错了，用户第一次点就会失败。"""
        with tempfile.TemporaryDirectory() as folder:
            res = subprocess.run(['/usr/bin/osacompile', '-o', f'{folder}/a.scpt', '-e', fsevents._ask_script()], capture_output=True, text=True)
            self.assertEqual((res.returncode, res.stderr), (0, ''))

    def test_broken_rule_never_goes_live(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(fsevents, 'rule', return_value='bad bad'):
            self.assertNotEqual(self.install(folder, fsevents.install_script('x', folder)).returncode, 0)
            self.assertEqual(os.listdir(folder), [])

    def test_odd_user_name_is_refused(self):
        for name in ('', 'a b', "a'; rm", 'ALL,x', 'a\nb', '-x'):
            with self.subTest(name), self.assertRaises(ValueError):
                fsevents.rule(name)


if __name__ == '__main__':
    unittest.main()
