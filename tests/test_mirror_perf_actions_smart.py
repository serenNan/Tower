import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.machine import mirror_perf_actions as actions
from tower_plugins.machine import mirror_perf_actions_smart as smart
from tower_plugins.machine import mirror_perf_verify as verify

G = 1024 ** 3


class _CP:
    def __init__(self, stdout='', stderr='', returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class TestMirrorPerfActionsSmart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log_file = Path(self.tmp.name) / 'perf-actions.log'
        self.env_patch = mock.patch.dict(os.environ, {'TOWER_PERF_ACTIONS_LOG': str(self.log_file)})
        self.env_patch.start()
        self.refresh_patch = mock.patch.object(actions, '_trigger_refresh')
        self.refresh_patch.start()

    def tearDown(self):
        self.refresh_patch.stop()
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_simulators_shutdown_ok(self):
        booted_json = json.dumps({
            'devices': {'iOS-18-2': [{'udid': 'U1', 'name': 'iPhone 16', 'state': 'Booted'}]}
        })
        my_uid = os.getuid()

        def fake_run(cmd, **kwargs):
            if cmd[:3] == ['xcrun', 'simctl', 'list']:
                return _CP(stdout=booted_json, returncode=0)
            if cmd[:3] == ['xcrun', 'simctl', 'shutdown']:
                return _CP(returncode=0)
            if cmd[0] == 'ps':
                return _CP(stdout=f'9001 {my_uid} /Applications/Xcode.app/Contents/Developer/Applications/Simulator.app/Contents/MacOS/Simulator\n')
            raise AssertionError(cmd)

        with mock.patch.object(smart.subprocess, 'run', side_effect=fake_run), \
                mock.patch.object(smart.os, 'kill') as kill_mock:
            code, raw = actions.post({'action': 'simulators_shutdown'})
        payload = json.loads(raw)
        self.assertEqual(code, 200)
        self.assertTrue(payload['ok'])
        self.assertIn('1 台', payload['message'])
        kill_mock.assert_called_once_with(9001, signal.SIGTERM)
        self.assertIn('SIM_SHUTDOWN ok before=1', self.log_file.read_text(encoding='utf-8'))

    def app(self, action, alive, name='DemoTool', memory=(1.9 * G, 600 * 1024 ** 2), sizes=None, open_rc=0, folder='', left=None, refuse='', deny=(), changed=()):
        """alive：每次列进程时应用里的 (pid, 文件名)，最后一项一直沿用；deny：发信号会失败的 pid；changed：发信号前一刻编号已归了别的程序。"""
        bundle = Path(self.tmp.name) / folder / f'{name}.app'
        bundle.mkdir(parents=True)
        states, opened, waited = list(alive), [], []

        def procs():
            now = states.pop(0) if len(states) > 1 else states[0]
            return [(pid, f'{bundle}/Contents/{part}') for pid, part in now]

        def query(pid, field):
            return '/b/other' if pid in changed else f'{bundle}/Contents/MacOS/Demo'

        def run(cmd, **kwargs):
            opened.append(cmd)
            return _CP(returncode=open_rc, stderr='boom' if open_rc else '')

        def kill(pid, sig):
            if pid in deny:
                raise PermissionError(pid)

        def wait_gone(pids, seconds):
            waited.append(sorted(pids))
            return left or {}

        with mock.patch.object(smart, '_user_procs_comm', side_effect=procs), \
                mock.patch.object(smart.verify, 'memory', side_effect=(lambda pids: sum(sizes[pid] for pid in pids)) if sizes else list(memory)), \
                mock.patch.object(smart, '_ps_query', side_effect=query), \
                mock.patch.object(smart.verify, 'process_table', return_value={}), \
                mock.patch.object(smart.verify, 'session_pids', return_value={4200} if refuse == 'session' else set()), \
                mock.patch.object(smart.verify, 'wait_gone', side_effect=wait_gone), \
                mock.patch.object(smart.time, 'sleep'), mock.patch.object(smart.subprocess, 'run', side_effect=run), \
                mock.patch.object(smart.os, 'kill', side_effect=kill) as kills:
            code, raw = actions.post({'action': action, 'bundle': str(bundle)})
        self.waited = waited
        return code, json.loads(raw), [call.args for call in kills.call_args_list], opened, str(bundle)

    OLD, NEW, HELPER = [(4200, 'MacOS/Demo')], [(4300, 'MacOS/Demo'), (4301, 'Frameworks/Helper')], [(4301, 'Frameworks/Helper')]

    def test_restart_reports_memory_before_and_after(self):
        code, got, kills, opened, bundle = self.app('app_restart', [self.OLD, [], self.NEW])
        self.assertEqual((code, got['message']), (200, 'DemoTool 1.9G → 600M（刚启动，用着会涨一些）'))
        self.assertEqual(kills, [(4200, signal.SIGTERM)])
        self.assertEqual(opened, [['open', '-g', '-a', bundle]])
        self.assertRegex(self.log_file.read_text(encoding='utf-8'), r'APP_RESTART .*before=1\.9G after=600M')

    def test_part_that_never_exited_still_counts_in_the_after_figure(self):
        """OrbStack 重启的只是界面，占内存的虚拟机没退：不能报成 1.4G → 27M。"""
        vm = (4201, 'Frameworks/Helper')
        code, got, *_ = self.app('app_restart', [[*self.OLD, vm], [vm], [(4300, 'MacOS/Demo'), vm]], sizes={4200: 30 * 1024 ** 2, 4201: 1.4 * G, 4300: 27 * 1024 ** 2})
        self.assertEqual((code, got['message']), (200, 'DemoTool 已重启，占用没怎么降（1.4G → 1.4G）'))

    def test_helpers_still_leaving_are_waited_for_before_measuring(self):
        helper = (4201, 'Frameworks/Helper')
        for action in ('app_restart', 'app_quit'):
            self.app(action, [[*self.OLD, helper], [helper], self.NEW], folder=action)
            self.assertEqual(self.waited, [[4200], [4201]], action)  # 否则正在退的旧部分会被算成「没怎么降」

    def test_orbstack_is_refused_even_from_an_old_page(self):
        for action in ('app_restart', 'app_quit'):
            code, got, kills, opened, _ = self.app(action, [self.OLD], name='OrbStack', folder=action)
            self.assertEqual((code, kills, opened), (403, [], []))
            self.assertIn('数据库', got['error'])

    def test_app_that_reopens_itself_counts_and_is_not_opened_twice(self):
        code, got, _, opened, _ = self.app('app_restart', [self.OLD, self.NEW])
        self.assertEqual((code, got['ok'], opened), (200, True, []))

    def test_only_a_helper_coming_back_is_not_a_restart(self):
        code, got, *_ = self.app('app_restart', [self.OLD, [], self.HELPER], folder='a')
        self.assertEqual((code, got['ok']), (500, False))
        self.assertIn('没能重新打开', got['error'])

    def test_new_process_that_dies_while_settling_is_not_a_restart(self):
        code, got, *_ = self.app('app_restart', [self.OLD, [], self.NEW, []])
        self.assertEqual((code, got['ok']), (500, False))

    def test_main_process_that_keeps_crashing_is_not_a_restart(self):
        flapping = [[(4300 + n, 'MacOS/Demo')] for n in range(40)]  # 每次看都换了编号
        code, got, *_ = self.app('app_restart', [self.OLD, [], *flapping])
        self.assertEqual((code, got['ok']), (500, False))

    def test_quit_reports_freed_memory_and_does_not_reopen(self):
        code, got, _, opened, _ = self.app('app_quit', [self.OLD, []], memory=(1.9 * G, 0))
        self.assertEqual((code, got['message'], opened), (200, '已退出 DemoTool，腾出 1.9G', []))

    def test_app_that_refuses_to_exit_is_not_reported_as_done(self):
        for action in ('app_quit', 'app_restart'):
            with self.subTest(action):
                code, got, _, opened, _ = self.app(action, [self.OLD], folder=action, left={4200: 'S'})
                self.assertEqual((code, got['ok'], opened), (500, False, []))
                self.assertIn('没退出', got['error'])

    def test_every_main_process_is_checked_even_if_one_could_not_be_signalled(self):
        both = [(4200, 'MacOS/Demo'), (4201, 'MacOS/Demo')]
        _, _, kills, *_ = self.app('app_quit', [both, []], deny=(4201,))
        self.assertEqual(kills, [(4200, signal.SIGTERM), (4201, signal.SIGTERM)])
        self.assertEqual(self.waited, [[4200, 4201]])

    def test_pid_taken_over_by_another_program_is_not_signalled(self):
        both = [(4200, 'MacOS/Demo'), (4201, 'MacOS/Demo')]
        _, got, kills, *_ = self.app('app_quit', [both, []], changed=(4201,))
        self.assertEqual((got['ok'], kills, self.waited), (True, [(4200, signal.SIGTERM)], [[4200]]))
        code, got, kills, *_ = self.app('app_quit', [self.OLD], changed=(4200,), folder='x')
        self.assertEqual((code, got.get('skipped'), kills), (200, True, []))

    def test_failed_open_says_the_app_is_closed_now(self):
        code, got, *_ = self.app('app_restart', [self.OLD, []], open_rc=1)
        self.assertEqual((code, got['ok']), (500, False))
        self.assertIn('没能重新打开', got['error'])

    def test_input_method_is_left_to_the_system_to_bring_back(self):
        code, got, _, opened, _ = self.app('app_restart', [self.OLD, []], name='DoubaoIme', folder='Input Methods', memory=(1.4 * G, 0))
        self.assertEqual((code, opened), (200, []))
        self.assertEqual(got['message'], '豆包输入法 已退出，腾出 1.4G，下次打字时系统会自动打开')

    def test_not_running_protected_browser_and_session_apps(self):
        code, got, kills, *_ = self.app('app_quit', [[]])
        self.assertEqual((code, got['skipped'], kills), (200, True, []))
        for name in ('Tower', 'Ghostty', 'Terminal', 'Google Chrome', 'Google Chrome Beta', 'Google Chrome for Testing'):  # 终端里跑着全部会话；浏览器按包名关会连别的实例一起关
            with self.subTest(name):
                code, got, kills, *_ = self.app('app_quit', [self.OLD], name=name)
                self.assertEqual((code, got['ok'], kills), (403, False, []))
        code, got, kills, *_ = self.app('app_quit', [self.OLD], folder='s', refuse='session')
        self.assertEqual((code, got['ok'], kills), (409, False, []))
        self.assertIn('会话', got['error'])

    def stop(self, body, uid=None, comm='/opt/homebrew/bin/node', cmd='node diag.mjs', left=None, identity=''):
        info = {'uid=': str(os.getuid() if uid is None else uid), 'comm=': comm, 'args=': cmd}
        with mock.patch.object(smart, '_ps_query', side_effect=lambda pid, field: info[field]), \
                mock.patch.object(smart.verify, 'identity_error', return_value=identity) as check, \
                mock.patch.object(smart.verify, 'memory', return_value=200 * 1024 ** 2), \
                mock.patch.object(smart.verify, 'wait_gone', return_value=left or {}), \
                mock.patch.object(smart.os, 'kill') as kill:
            code, raw = actions.post({'action': 'proc_stop', 'pid': 7777, 'started': 500, **body})
        self.checked = check.call_args_list
        return code, json.loads(raw), kill

    def test_proc_stop_confirms_exit(self):
        code, got, kill = self.stop({'expected_comm': 'node'})
        self.assertEqual((code, got['message']), (200, '已停止 node，腾出 200M'))
        self.assertEqual(self.checked, [mock.call(7777, 500)])
        kill.assert_called_once_with(7777, signal.SIGTERM)

    def test_slow_process_check_is_explained_in_plain_words(self):
        slow = smart.subprocess.TimeoutExpired(['ps', '-axo'], 5)
        with mock.patch.object(smart, '_ps_query', side_effect=['501' if os.getuid() == 501 else str(os.getuid()), '/b/node', 'node a.mjs']), \
                mock.patch.object(smart.verify, 'identity_error', side_effect=slow), mock.patch.object(smart.os, 'kill') as kill:
            code, raw = actions.post({'action': 'proc_stop', 'pid': 7777, 'started': 500})
        kill.assert_not_called()
        self.assertEqual((code, json.loads(raw)['error']), (500, '电脑太忙，没核对完；稍等刷新后看结果，再决定要不要重点'))

    def test_proc_stop_refusals(self):
        cases = ((409, {'expected_comm': 'node'}, {'comm': '/b/python3', 'cmd': 'python3 a.py'}),   # pid 被别的进程用了
                 (409, {'expected_comm': 'node'}, {'identity': '目标已经变了'}),                    # 同名但不是原来那个
                 (403, {'expected_comm': 'claude'}, {'comm': '/u/claude', 'cmd': 'claude --model x'}),
                 (403, {}, {'uid': 0, 'comm': '/usr/bin/python3', 'cmd': 'python3 sys.py'}),
                 (400, {'pid': True}, {}))
        for want, body, proc in cases:
            with self.subTest(body=body, proc=proc):
                code, got, kill = self.stop(body, **proc)
                self.assertEqual((code, got['ok']), (want, False))
                kill.assert_not_called()

    def test_proc_that_cannot_be_stopped_is_said_plainly(self):
        code, got, _ = self.stop({}, left={7777: 'U'})
        self.assertEqual((code, got['ok']), (409, False))
        self.assertIn('重启电脑', got['error'])
        code, got, _ = self.stop({}, left={7777: 'S'})  # 只是退得慢，不能说成停不掉
        self.assertEqual((code, got['ok']), (409, False))
        self.assertNotIn('重启电脑', got['error'])


class VerifyTests(unittest.TestCase):
    """核对用真进程：真退出、忽略信号、已成僵尸三种情况。"""

    def child(self, code):
        proc = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        proc.stdout.readline()
        return proc

    def test_exited_zombie_counts_as_gone(self):
        proc = self.child('import time;print(1,flush=True);time.sleep(60)')
        os.kill(proc.pid, signal.SIGTERM)
        self.assertEqual(verify.wait_gone([proc.pid], 3), {})  # 父进程还没回收，已是僵尸

    def test_survivor_is_reported_after_the_deadline(self):
        proc = self.child('import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);print(1,flush=True);time.sleep(60)')
        os.kill(proc.pid, signal.SIGTERM)
        started = time.monotonic()
        self.assertEqual(list(verify.wait_gone([proc.pid], 0.5)), [proc.pid])
        self.assertLess(time.monotonic() - started, 3)
        self.assertGreater(verify.memory([proc.pid]), 1024 ** 2)

    def test_identity_needs_same_start_time_and_no_session(self):
        now = time.time()
        table = {10: (1, 5000, 'grep'), 20: (1, 90, '/u/claude'), 21: (20, 60, 'zsh'), 22: (21, 50, 'grep')}
        self.assertEqual(verify.session_pids(table), {20, 21, 22})
        with mock.patch.object(verify, 'process_table', return_value=table) as listed, \
                mock.patch.object(verify, 'start_time', side_effect=lambda pid: now - 50 if pid in table else None):
            for started in (now - 50, now - 45):  # 面板上的时刻是推算的，差几秒正常
                self.assertEqual(verify.identity_error(10, started), '')
            for pid, started in ((10, now - 9000), (10, None), (11, now), (10, True)):
                self.assertIn('变了', verify.identity_error(pid, started))
            self.assertIn('会话', verify.identity_error(22, now - 50))
            listed.reset_mock()
            self.assertEqual(verify.identity_error(22, now - 50, allow_session=True), '')
            listed.assert_not_called()

    def test_orphan_still_owned_by_a_live_session_counts_as_session(self):
        table = {20: (5, 90, '/u/claude'), 30: (1, 50, '/b/rg'), 31: (30, 40, '/b/rg')}
        with mock.patch.object(verify.perf_owner, 'adopt', return_value={**table, 30: (20, 50, '/b/rg')}):
            self.assertEqual(verify.session_pids(table), {20, 30, 31})

    def test_real_start_time_does_not_drift(self):
        first = verify.start_time(os.getpid())
        self.assertAlmostEqual(first, time.time() - verify.process_table()[os.getpid()][1], delta=5)
        self.assertEqual(first, verify.start_time(os.getpid()))
        self.assertIsNone(verify.start_time(999999))

    def test_real_process_table_knows_this_test(self):
        table = verify.process_table()
        self.assertEqual(table[os.getpid()][0], os.getppid())
        self.assertGreater(len(table), 20)

    def test_size_text(self):
        self.assertEqual([verify.size(n) for n in (0, 600 * 1024 ** 2, 1.9 * G)], ['0M', '600M', '1.9G'])


if __name__ == '__main__':
    unittest.main()
