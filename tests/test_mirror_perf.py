"""性能缓存采集：命令均 mock，不启动采集线程或真实服务。"""
import json
import subprocess
import threading
import sys
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.machine.mirror_perf as p
G = 1024 ** 3
REAL_THREAD = threading.Thread
SYSCTL = '''vm.swapusage: total = 1024.00M  used = 256.00M  free = 768.00M (encrypted)
vm.loadavg: { 4.25 3.50 3.00 }
kern.memorystatus_vm_pressure_level: 1
hw.memsize: 25769803776
'''
VM = '''Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free: 100.
Pages speculative: 20.
Pages occupied by compressor: 50.
'''
PS = ''' 1 1024 0.0 0:01.10 /usr/bin/claude
 2 2048 0.0 0:02.20 /opt/homebrew/bin/codex
 3 3072 0.0 0:03.30 /usr/bin/claude
 4 4096 0.0 0:04.40 /opt/homebrew/bin/codex
 5 5000 0.0 0:05.50 /Applications/Google Chrome Helper
 6 6000 0.0 1-02:03:04.50 /usr/libexec/chronod
'''
ARGS = '''1 90 01:00 S claude --resume x
2 90 01:00 S+ codex -m gpt-6 exec hello
3 90 01:00 S claude --chrome-native-host
4 90 01:00 U codex app-server
'''
TOP = 'Processes: 3 total\nPID MEM\n1 9G\n6 70M+\n'
FOOTPRINT = {1: G // 2, 2: 100 * 1024 ** 2}
class PerfTests(unittest.TestCase):
    def setUp(self):
        p._cache.clear()
        p._args.clear()
        p._footprints.clear()
        p._previous.clear()
        p._last_slow = p._last_app = None
        p._measured = False
        p._cpu.clear()
        p._slow_error = None
        p._fast_error = None
        p._slow_thread = None
        p._slow_running = False
        p._processes = []
        p._idle = set()
        saved = mock.patch.object(p.perf_history, 'record', return_value=None)  # 别往真的历史文件里写
        saved.start()
        self.addCleanup(saved.stop)
        patcher = mock.patch.object(p.threading, 'Thread')
        thread = patcher.start()
        self.addCleanup(patcher.stop)
        thread.side_effect = lambda target, **kw: mock.Mock(start=target, is_alive=lambda: False)
        reader = mock.patch.object(p, 'read_footprints', side_effect=self.footprints)
        self.reader = reader.start()
        self.addCleanup(reader.stop)
        self.addCleanup(p._cache.clear)
    def footprints(self, pids):
        return {pid: FOOTPRINT[pid] for pid in pids if pid in FOOTPRINT}
    def commands(self, command, **kwargs):
        self.assertTrue(kwargs['check'])
        self.assertGreater(kwargs['timeout'], 0)
        self.assertEqual(kwargs['timeout'], 15 if command[0] == 'top' or 'args=' in command[-1] else 3)
        out = {'sysctl': SYSCTL, 'vm_stat': VM, 'top': TOP}
        if command[0] == 'ps':
            output = ARGS if 'args=' in command[-1] else PS
        else:
            output = out[command[0]]
        return mock.Mock(stdout=output)
    def refresh(self, now=100):
        with mock.patch.object(p.subprocess, 'run', side_effect=self.commands) as run:
            self.assertTrue(p.refresh(now))
        return run
    def test_sysctl_and_vm_stat_units(self):
        d = p.parse_sysctl(SYSCTL)
        self.assertEqual(d['swap'], {'used': G / 4, 'total': G, 'percent': 25})
        self.assertEqual(d['load']['one'], 4.25)
        self.assertEqual(d['pressure'], {'value': 1, 'label': '正常'})
        m = p.parse_vm_stat(VM, 24 * G)
        self.assertEqual(m, {'total': 24 * G, 'used': 24 * G - 120 * 16384, 'compressed': 50 * 16384})
        self.assertEqual(p.parse_sysctl(SYSCTL.replace('1024.00M', '1.00G'))['swap']['total'], G)
    def test_ps_preserves_spaces_and_cpu_time(self):
        procs = p.parse_ps(PS)
        self.assertEqual(procs[4]['name'], 'Google Chrome Helper')
        self.assertEqual(procs[4]['rss'], 5000 * 1024)
        self.assertEqual(procs[5]['time'], 93784.5)
        self.assertEqual(p.parse_ps('bad row\n'), [])
    def test_filters_sessions_and_aggregates_memory(self):
        self.refresh()
        d = p.snapshot(100)
        self.assertEqual(d['claude'], {'count': 1, 'memory': G / 2})
        self.assertEqual(d['codex'], {'count': 1, 'memory': 100 * 1024 ** 2, 'idle': 0})
        self.assertEqual(d['largest'], {'name': 'claude', 'count': 2, 'memory': G / 2 + 3072 * 1024})
        self.assertEqual(d['chronod'], {'count': 1, 'memory': 70 * 1024 ** 2})
        self.reader.assert_called_once_with([1, 2, 3, 4, 5, 6])  # 自己的进程一次读全
        self.assertEqual(p._waiting, {4})
        json.dumps(d)
    def test_fast_tick_skips_args_and_footprint_until_sixty_seconds(self):
        self.refresh()
        run = self.refresh(115)
        self.assertEqual(len(run.call_args_list), 3)
        self.assertEqual(p.snapshot(115)['codex']['idle'], 1)
        self.assertEqual(self.reader.call_count, 1)
        self.assertEqual(len(self.refresh(160).call_args_list), 4)
        self.assertEqual(self.reader.call_count, 2)
    def test_system_memory_comes_from_top_every_five_minutes_and_never_overrides_own(self):
        def tops(run):
            return sum(call.args[0][0] == 'top' for call in run.call_args_list)
        self.assertEqual([tops(self.refresh(now)) for now in (100, 160, 220, 280, 340, 399, 400)], [1, 0, 0, 0, 0, 0, 1])
        self.assertEqual((p._footprints[1], p._footprints[6]), (G // 2, 70 * 1024 ** 2))
    def test_top_failure_keeps_own_memory_and_records_error(self):
        def command(cmd, **kwargs):
            if cmd[0] == 'top':
                raise OSError('top timeout')
            return self.commands(cmd, **kwargs)
        with mock.patch.object(p.subprocess, 'run', side_effect=command):
            self.assertTrue(p.refresh(100))
        d = p.snapshot(100)
        self.assertEqual((d['claude']['memory'], d['chronod']['memory']), (G / 2, 6000 * 1024))
        self.assertIn('top: top timeout', d['last_error'])
    def test_cpu_is_averaged_between_samples_not_instant(self):
        spike = PS.replace(' 2 2048 0.0 0:02.20', ' 2 2048 455.0 0:02.20')
        later = spike.replace('0:02.20', '0:05.20').replace('0:05.50', '0:05.51')
        def at(now, text):
            with mock.patch.object(p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(stdout=text)
                                   if cmd[0] == 'ps' and 'args=' not in cmd[-1] else self.commands(cmd, **kw)):
                self.assertTrue(p.refresh(now))
            return {proc['pid']: round(proc['cpu'], 1) for proc in p._processes}
        self.assertEqual(at(100, spike)[2], 0)          # 第一次没有前值，不信 ps 的瞬时数
        self.assertEqual(at(115, later)[2], 20.0)       # 15 秒用了 3 秒
        self.assertEqual(at(117, later)[2], 20.0)       # 隔太近不重算，沿用上一次
        self.assertEqual(at(132, later)[2], 0)
    def test_idle_requires_five_seconds_and_less_than_one_percent(self):
        self.refresh()
        self.refresh(104)
        self.assertEqual(p.snapshot(104)['codex']['idle'], 0)
        self.refresh(109)
        self.assertEqual(p.snapshot(109)['codex']['idle'], 1)
        with mock.patch.object(p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(stdout=PS.replace('0:02.20', '0:02.25')) if cmd[0] == 'ps' else self.commands(cmd, **kw)):
            self.assertTrue(p.refresh(114))
        self.assertEqual(p.snapshot(114)['codex']['idle'], 0)
    def test_codex_model_argument_and_exact_basename(self):
        d = p.parse_ps('7 100 0 0:00.00 /bin/notclaude\n8 100 0 0:00.00 /bin/codex\n9 100 0 0:00.00 /bin/codex')
        args = {7: 'claude', 8: 'codex -m x', 9: 'codex --model x'}
        self.assertEqual(p.session_ids(d, args), {'claude': [], 'codex': [8]})
    def test_threshold_boundaries_and_highest_level(self):
        self.refresh()
        base = p.snapshot(100)
        # pressure, swap %, load, chronod bytes, expected
        cases = [(1, 80, 20, G, 'normal'), (1, 99, 4, 0, 'normal'),
                 (2, 89.9, 4, 0, 'warning'), (2, 90, 4, 0, 'warning'),
                 (2, 93, 4, 0, 'warning'), (4, 0, 4, 0, 'critical'),
                 (1, 25, 20.01, 0, 'warning'), (1, 25, 30.01, 0, 'warning'),
                 (1, 25, 4, G + 1, 'warning'), (1, 25, 4, 3 * G, 'warning'),
                 (1, 25, 4, 3 * G + 1, 'critical'), (1, 25, 4, 4 * G, 'critical'),
                 (4, 99, 4, 0, 'critical')]
        for pressure, swap, load, chrono, expected in cases:
            with self.subTest(values=(pressure, swap, load, chrono)):
                d = {**base, 'pressure': {'value': pressure}, 'swap': {'percent': swap},
                     'load': {'one': load}, 'chronod': {'memory': chrono}}
                self.assertEqual(p.classify(d), expected)
    def test_session_tests_do_not_turn_the_dot_yellow(self):
        self.refresh()
        p._cache['alerts'] = [{'kind': 'pytest_high_n', 'level': 'warning', 'text': 'pytest 高并发', 'memory': G, 'pid': 9}]
        self.assertEqual(p.snapshot(100)['level'], 'normal')
        p._cache['alerts'].append({'kind': 'lark', 'level': 'warning', 'text': '飞书 占 4.0G · 建议重启飞书', 'memory': 4 * G, 'pid': 0})
        d = p.snapshot(100)
        self.assertEqual((d['level'], d['summary'].split(' · ')[0]), ('warning', '●飞书 占 4.0G'))
    def test_plan_and_headline_are_published(self):
        self.refresh()
        d = p.snapshot(100)
        self.assertEqual(set(d['plan']), {'fix', 'programs', 'note', 'totals', 'by_app', 'unplaced'})
        self.assertEqual(d['headline'], '内存正常 · 没有要处理的')
        self.assertEqual(p.snapshot(161)['headline'], '采集停了，下面是旧数据')
    def test_red_summary_and_stale_exact_boundary(self):
        self.refresh()
        p._cache.update(pressure={'value': 4}, largest={'name': 'chronod', 'memory': 6.5 * G, 'count': 1})
        d = p.snapshot(160)
        self.assertEqual((d['level'], d['summary']), ('critical', '⚠ 内存吃紧 · 该清理了 · chronod 6.5G'))
        stale = p.snapshot(160.01)
        self.assertEqual((stale['level'], stale['summary'], stale['updated_at']), ('stale', '采集停了', 100))
    def test_warning_and_normal_summary(self):
        self.refresh()
        self.assertEqual(p.snapshot(100)['summary'], '●压力正常 · 交换 25% · 负载 4')
        cases = [(1, 99, 4, 0, 'normal', '压力正常'), (2, 93, 4, 0, 'warning', '内存偏紧'),
                 (1, 25, 25, 0, 'warning', '负载偏高'), (1, 93, 31, 0, 'warning', '负载偏高'),
                 (1, 25, 4, 6.5 * G, 'critical', 'chronod 占 6.5G · 该清理了'), (2, 93, 4, 4 * G, 'critical', 'chronod 占 4.0G · 该清理了'),
                 (1, 25, 25, 1.5 * G, 'warning', 'chronod 占 1.5G')]
        for pressure, swap, load, chrono, level, reason in cases:
            with self.subTest(reason=reason, pressure=pressure, load=load):
                p._cache.update(pressure={'value': pressure}, swap={'percent': swap},
                                load={'one': load}, chronod={'memory': chrono})
                data = p.snapshot(100)
                self.assertEqual(data['level'], level)
                self.assertIn(reason, data['summary'])
                if pressure == 1: self.assertNotIn('内存吃紧', data['summary'])
    def test_footprint_failure_falls_back_to_rss_and_records_error(self):
        p._last_app = 100  # 这一轮不跑 top
        with mock.patch.object(p, 'read_footprints', side_effect=OSError('no libproc')):
            self.refresh()
        d = p.snapshot(100)
        self.assertEqual(d['claude']['memory'], 1024 * 1024)
        self.assertIn('footprint', d['last_error'])
        self.assertEqual(d['updated_at'], 100)
        self.refresh(115)
        self.assertIn('footprint', p.snapshot(115)['last_error'])
        self.refresh(160)
        self.assertIsNone(p.snapshot(160)['last_error'])
    def test_whole_machine_totals_wait_until_everything_is_measured_once(self):
        """刚启动时系统进程还没读到真实占用，合计会少十几个 G；记进历史就成了「涨了十几个 G」。"""
        def no_top(cmd, **kwargs):
            if cmd[0] == 'top':
                raise subprocess.TimeoutExpired('top', 15)
            return self.commands(cmd, **kwargs)
        def empty_top(cmd, **kwargs):
            return mock.Mock(stdout='PID MEM\n') if cmd[0] == 'top' else self.commands(cmd, **kwargs)
        for at, command in ((100, no_top), (160, empty_top)):  # 超时，或正常结束却只有表头
            with mock.patch.object(p.subprocess, 'run', side_effect=command):
                p.refresh(at)
            self.assertIsNone(p.snapshot(at)['plan']['totals'])
            self.assertIn('top', p.snapshot(at)['last_error'])
        self.refresh(220)  # 一次都没读到过就下一轮再读，不等五分钟
        self.assertGreater(p.snapshot(220)['plan']['totals']['system'], 0)
        with mock.patch.object(p.subprocess, 'run', side_effect=no_top):  # 之后偶尔读不到就沿用上次的
            p.refresh(900)
        self.assertGreater(p.snapshot(900)['plan']['totals']['system'], 0)
    def test_command_failures_keep_last_good_data_and_time(self):
        self.refresh()
        before = p.snapshot(100)
        for error in [OSError('missing'), subprocess.CalledProcessError(1, 'sysctl'), ValueError('bad')]:
            with self.subTest(error=error), mock.patch.object(p.subprocess, 'run', side_effect=error):
                self.assertFalse(p.refresh(115))
            after = p.snapshot(115)
            self.assertEqual(after['updated_at'], 100)
            self.assertEqual(after['swap'], before['swap'])
            self.assertTrue(after['last_error'])
        self.refresh(130)
        self.assertIsNone(p.snapshot(130)['last_error'])
    def test_malformed_required_commands_do_not_publish(self):
        self.refresh()
        for target in ['sysctl', 'vm_stat', 'ps']:
            with self.subTest(target=target), mock.patch.object(p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(stdout='broken') if cmd[0] == target else self.commands(cmd, **kw)):
                self.assertFalse(p.refresh(115))
            self.assertEqual(p.snapshot(115)['updated_at'], 100)
    def test_args_failure_keeps_known_session_filter(self):
        self.refresh()
        def command(cmd, **kwargs):
            if cmd[0] == 'ps' and 'args=' in cmd[-1]:
                raise OSError('args unavailable')
            return self.commands(cmd, **kwargs)
        with mock.patch.object(p.subprocess, 'run', side_effect=command):
            self.assertTrue(p.refresh(160))
        self.assertEqual(p.snapshot(160)['claude']['count'], 1)
        self.assertIn('args unavailable', p.snapshot(160)['last_error'])
    def test_request_snapshot_never_runs_commands_and_returns_copy(self):
        self.refresh()
        with mock.patch.object(p.subprocess, 'run') as run:
            d = p.snapshot(100)
        run.assert_not_called()
        d['swap']['percent'] = 99
        self.assertEqual(p.snapshot(100)['swap']['percent'], 25)
    def test_empty_snapshot_and_daemon_start_once(self):
        self.assertEqual(p.snapshot(100)['level'], 'stale')
        self.assertEqual(p.snapshot(100)['load']['one'], 0)
        self.assertEqual(p.snapshot(100)['claude']['count'], 0)
        with mock.patch.object(p, '_thread', None), mock.patch.object(p.threading, 'Thread') as thread:
            thread.return_value.is_alive.return_value = True
            p.start()
            p.start()
        thread.assert_called_once_with(target=p._loop, daemon=True, name='mirror-perf')
        thread.return_value.start.assert_called_once()
    def test_load_downshifts_only_above_twenty(self):
        self.assertEqual(p.interval(20), 15)
        self.assertEqual(p.interval(20.01), 60)
        with mock.patch.object(p, 'refresh'), mock.patch.object(p, 'snapshot', return_value={'load': {'one': 21}}), mock.patch.object(p.time, 'sleep', side_effect=RuntimeError('stop')) as sleep:
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                p._loop()
        sleep.assert_called_once_with(60)
    def test_high_load_slows_memory_reading_to_five_minutes(self):
        busy = SYSCTL.replace('4.25', '21.0')
        with mock.patch.object(p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(stdout=busy) if cmd[0] == 'sysctl' else self.commands(cmd, **kw)):
            for now, reads in ((100, 1), (160, 1), (399, 1), (400, 2)):
                self.assertTrue(p.refresh(now))
                self.assertEqual(self.reader.call_count, reads, now)
    def test_partly_unreadable_processes_are_recorded(self):
        rows = ''.join(f' {pid} 1024 0.0 0:01.10 /b/x\n' for pid in range(100, 140))
        for got, want in ((29, 'footprint: 11/40'), (30, None)):  # 进程随时在退出，少几个是常态
            p._last_slow = None
            with mock.patch.object(p, 'read_footprints', return_value=dict.fromkeys(range(100, 100 + got), G)), mock.patch.object(
                    p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(stdout=rows) if cmd[0] == 'ps' and 'args=' not in cmd[-1] else self.commands(cmd, **kw)):
                self.assertTrue(p.refresh(100))
            self.assertIn(want, p.snapshot(100)['last_error']) if want else self.assertIsNone(p.snapshot(100)['last_error'])
    def test_orphans_are_hung_back_under_their_session(self):
        with mock.patch.object(p.perf_owner, 'adopt', side_effect=lambda tree, commands, sessions: {**tree, 1: (77, tree[1][1])}) as adopt:
            self.refresh(100)
        self.assertEqual((p._tree[1][0], adopt.call_args.args[2]), (77, [1, 2, 3, 4]))
        p._last_slow = None
        with mock.patch.object(p.perf_owner, 'adopt', side_effect=OSError('ps exit=1')):
            self.refresh(160)
        self.assertIn('owner: ps exit=1', p.snapshot(160)['last_error'])
    def test_each_round_is_offered_to_the_history(self):
        with mock.patch.object(p, 'refresh', return_value=True), mock.patch.object(p._cleaner, 'perform', return_value=False), \
                mock.patch.object(p.perf_history, 'record') as record, mock.patch.object(p.perf_history, 'error', 'history: 磁盘满'), mock.patch.object(p.time, 'sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                p._loop()
        record.assert_called_once()
        self.assertIn('磁盘满', p._cache['last_error'])
    def test_history_is_offered_again_once_owners_are_known(self):
        """快档刚跑完时新进程还没归属；只在那时记，分类就永远记不上。"""
        with mock.patch.object(p.time, 'time', return_value=100), mock.patch.object(p.perf_history, 'record', return_value=None) as record:
            self.refresh(100)
        record.assert_called_once()
        plan = record.call_args.args[0]['plan']
        self.assertTrue(plan['totals'])
        self.assertLess(plan['unplaced'], 100 * 1024 ** 2)  # 夹具里有几个进程没给父子关系
    def test_start_time_stays_put_between_rounds(self):
        with mock.patch.object(p.time, 'time', return_value=5000.0):
            self.refresh(100)
        with mock.patch.object(p.time, 'time', return_value=5003.0):  # ps 只精确到秒，抖动不该让按钮换身份
            self.refresh(160)
        self.assertEqual(p._tree[1], (90, 4940.0))
        with mock.patch.object(p.time, 'time', return_value=9000.0):  # 差得远就是编号换了主人
            self.refresh(220)
        self.assertEqual(p._tree[1], (90, 8940.0))
    def test_app_alert_matches_what_the_page_can_suggest(self):
        chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
        rows = ''.join(f' {pid} 1024 0.0 0:01.10 {chrome}\n' for pid in (7, 8))
        args = ''.join(f'{pid} 1 01:00 S {chrome}\n' for pid in (7, 8))
        for size, want in ((5 * G, []), (8 * G, ['chrome'])):  # 两个各 5G 都没到线：不能只告警却没有可处理的
            p._last_slow = None
            with mock.patch.object(p, 'read_footprints', return_value={7: size, 8: G}), mock.patch.object(p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(
                    stdout=args if 'args=' in cmd[-1] else rows) if cmd[0] == 'ps' else self.commands(cmd, **kw)):
                self.assertTrue(p.refresh(100))
            d = p.snapshot(100)
            self.assertEqual([a['kind'] for a in d['alerts']], want)
            self.assertEqual(len(d['plan']['fix']), len(want))
    def test_other_users_processes_are_not_read_directly(self):
        rows = ' 1 501 1024 0.0 0:01.10 /usr/bin/claude\n 9 0 1024 0.0 0:01.10 /usr/sbin/authd\n'
        with mock.patch.object(p.os, 'getuid', return_value=501), mock.patch.object(
                p.subprocess, 'run', side_effect=lambda cmd, **kw: mock.Mock(stdout=rows) if cmd[0] == 'ps' and 'args=' not in cmd[-1] else self.commands(cmd, **kw)):
            self.assertTrue(p.refresh(100))
        self.reader.assert_called_once_with([1])
    def test_failed_slow_refresh_retains_good_footprints(self):
        self.refresh()
        before = p.snapshot(100)['claude']['memory']
        with mock.patch.object(p, 'read_footprints', side_effect=OSError('no libproc')):
            self.refresh(160)
        self.assertEqual(p.snapshot(160)['claude']['memory'], before)
        self.refresh(175)
        self.assertIn('footprint', p.snapshot(175)['last_error'])
        self.refresh(220)
        self.assertIsNone(p.snapshot(220)['last_error'])
    def test_aggregated_largest_does_not_trigger_warning(self):
        self.refresh()
        procs = p.parse_ps('1 2097152 0 0:00.00 /bin/claude\n7 2097152 0 0:00.00 /bin/claude')
        data = p._group(procs, {'claude': [1, 7], 'codex': []}, 100)
        self.assertEqual(data['largest'], {'name': 'claude', 'count': 2, 'memory': 2.5 * G})
        base = p.snapshot(100); base.update(data)
        base['largest'].update(memory=8.6 * G, count=29)
        self.assertEqual(p.classify(base), 'normal')
        base['pressure']['value'] = 4
        self.assertIn('claude ×29 8.6G', p._summary(base, 'critical'))
    def test_reserved_worker_is_not_started_twice(self):
        with mock.patch.object(p.threading, 'Thread') as thread:
            thread.return_value.is_alive.return_value = False
            self.refresh(); self.refresh(160)
            thread.assert_called_once()
    def test_worker_does_not_block_fast_or_overwrite_timestamp(self):
        entered, release = threading.Event(), threading.Event()
        def read(pids):
            entered.set(); release.wait(3)
            return self.footprints(pids)
        with mock.patch.object(p.threading, 'Thread', REAL_THREAD), mock.patch.object(p.subprocess, 'run', side_effect=self.commands), \
                mock.patch.object(p, 'read_footprints', side_effect=read) as reader:
            try:
                self.assertTrue(p.refresh(100))
                self.assertTrue(entered.wait(1))
                worker = p._slow_thread
                self.assertTrue(worker.is_alive())
                self.assertTrue(p.refresh(115))
                self.assertIs(p._slow_thread, worker)
                self.assertEqual(p.snapshot(115)['updated_at'], 115)
            finally:
                release.set()
                if p._slow_thread is not None:
                    p._slow_thread.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(p.snapshot(115)['updated_at'], 115)
        self.assertEqual(p.snapshot(115)['claude']['memory'], G / 2)
        reader.assert_called_once_with([1, 2, 3, 4, 5, 6])


class PerfLifecycleTests(unittest.TestCase):
    def test_stop_and_restart_never_spawns_duplicate_thread(self):
        """跑真 _loop（缩短间隔、mock 采集函数）：stop 能让线程退出，重开不重复起线程。"""
        import threading
        self.addCleanup(p._stop.clear)
        ticked = threading.Event()
        ticks = 0

        def fake_refresh():
            nonlocal ticks
            ticks += 1
            ticked.set()
            return True

        with mock.patch.object(p, '_thread', None), \
                mock.patch.object(p, 'refresh', side_effect=fake_refresh), \
                mock.patch.object(p._cleaner, 'perform', return_value=False), \
                mock.patch.object(p.perf_history, 'record'), \
                mock.patch.object(p, '_publish'), \
                mock.patch.object(p, 'snapshot', return_value={'load': {'one': 1}}), \
                mock.patch.object(p, 'interval', return_value=0.01):
            p.start()
            self.assertTrue(ticked.wait(1))
            first = p._thread
            p.start()  # 幂等：活着时不重复起
            self.assertIs(p._thread, first)
            p.stop()
            first.join(timeout=1)
            self.assertFalse(first.is_alive(), 'stop() 后真 _loop 线程必须退出')
            before_restart = ticks
            ticked.clear()
            p.start()
            self.assertTrue(ticked.wait(1))
            second = p._thread
            self.assertIsNot(second, first)
            p.start()
            self.assertIs(p._thread, second)
            p.stop()
            second.join(timeout=1)
            self.assertFalse(second.is_alive())
            self.assertGreater(ticks, before_restart)


if __name__ == '__main__':
    unittest.main()
