"""mirror_perf 扩展异常检测与受监控进程真实 footprint 采集测试（全 mock）。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.machine.mirror_perf as p
import tower_plugins.machine.mirror_perf_alerts as alerts
from tests.test_mirror_perf import ARGS, FOOTPRINT, PS, SYSCTL, VM

G = 1024 ** 3
M = 1024 ** 2


class PerfAlertsTests(unittest.TestCase):
    def setUp(self):
        p._cache.clear()
        p._args.clear()
        p._footprints.clear()
        p._previous.clear()
        p._last_slow = p._last_app = None
        p._slow_error = None
        p._fast_error = None
        p._slow_thread = None
        p._slow_running = False
        p._processes = []
        p._idle = set()
        patcher = mock.patch.object(p.threading, 'Thread')
        thread = patcher.start()
        self.addCleanup(patcher.stop)
        thread.side_effect = lambda target, **kw: mock.Mock(start=target, is_alive=lambda: False)
        reader = mock.patch.object(p, 'read_footprints', side_effect=lambda pids: {pid: FOOTPRINT[pid] for pid in pids if pid in FOOTPRINT})
        reader.start()
        self.addCleanup(reader.stop)
        saved = mock.patch.object(p.perf_history, 'record', return_value=None)  # 别往真的历史文件里写
        saved.start()
        self.addCleanup(saved.stop)
        self.addCleanup(p._cache.clear)

    def test_parse_top_mem_units_and_suffixes(self):
        sample = 'PID   MEM\n359   22G+\n43639 111G\n95276 9568M-\n30742 4032K\n'
        parsed = alerts.parse_top_mem(sample)
        self.assertEqual(parsed[359], 22 * G)
        self.assertEqual(parsed[43639], 111 * G)
        self.assertEqual(parsed[95276], 9568 * M)
        self.assertEqual(parsed[30742], 4032 * 1024)

    def test_detect_alerts_thresholds_and_order(self):
        procs = [
            {'pid': 359, 'name': 'fseventsd', 'rss': 100 * M},
            {'pid': 43639, 'name': 'Finder', 'rss': 100 * M},
            {'pid': 95276, 'name': 'Microsoft Update Assistant', 'rss': 20 * M},
            {'pid': 73397, 'name': 'Python', 'rss': 600 * M},
            {'pid': 73398, 'name': 'Python', 'rss': 600 * M},
        ]
        args = {
            73396: '/bin/zsh -c python -m pytest -q -n 8 scripts/tests',
            73397: 'python -m pytest -q -n 8 scripts/tests',
            73398: 'python -m pytest -q -n 2 scripts/tests',
            73399: 'python -m pytest -q -n auto scripts/tests',
            73400: 'python -m pytest -q -n=6 scripts/tests',
        }
        procs.extend([
            {'pid': 73396, 'name': 'zsh', 'rss': 1 * M},
            {'pid': 73399, 'name': 'Python', 'rss': 500 * M},
            {'pid': 73400, 'name': 'Python', 'rss': 400 * M},
        ])
        mem = {359: 22 * G, 43639: 111 * G, 95276: 700 * M, 73396: 1 * M, 73397: 2 * G, 73398: 2 * G, 73399: 1 * G, 73400: 800 * M}
        found = alerts.detect_alerts(procs, args, mem)
        # zsh 与 python 同为 -n 8 时去重只留 python(73397) 1 条
        self.assertEqual([a['kind'] for a in found], ['finder', 'fseventsd', 'pytest_high_n', 'pytest_high_n', 'pytest_high_n', 'ms_update'])
        self.assertEqual(found[2]['pid'], 73397)
        self.assertEqual(found[0]['level'], 'critical')
        self.assertEqual(found[1]['level'], 'critical')
        self.assertIn('-n 8', found[2]['text'])
        self.assertIn('-n auto', found[3]['text'])
        self.assertIn('-n 6', found[4]['text'])
        self.assertEqual(found[5]['level'], 'warning')

    def test_only_a_running_pytest_counts(self):
        for want, cmd in ((0, 'claude -p 跑一下 pytest -n 8 tests'), (0, 'python3 report.py --title pytest -n 8'), (0, '/bin/zsh -c pytest -n 8'),
                          (0, 'python3 -c pytest -n 8'), (0, 'python3 pytest_x.py -n 8'), (0, 'python3 /b/tower-test -- pytest -n 8'),
                          (1, 'pytest -n 8'), (1, '/v/bin/pytest -n auto'), (1, '/v/bin/python3.12 /v/bin/pytest -n 8'),
                          (1, '/x/Python.app/Contents/MacOS/Python -u -X dev -m pytest -q -n 8'), (1, 'python -m pytest -n=6 t')):
            found = alerts.detect_alerts([{'pid': 9, 'name': 'x', 'rss': G}], {9: cmd}, {})
            self.assertEqual(len(found), want, cmd)

    def test_exact_thresholds_and_warning_summary(self):
        # 边界值：低于阈值不报，达到 2G/512M 报 warning，达到 5G 报 critical
        procs = [
            {'pid': 10, 'name': 'fseventsd', 'rss': 10 * M},
            {'pid': 11, 'name': 'Finder', 'rss': 10 * M},
            {'pid': 12, 'name': 'Microsoft Update Assistant', 'rss': 10 * M},
        ]
        self.assertEqual(alerts.detect_alerts(procs, {}, {10: 2 * G - 1, 11: 2 * G - 1, 12: 512 * M - 1}), [])
        warn = alerts.detect_alerts(procs, {}, {10: 2 * G, 11: 5 * G - 1, 12: 512 * M})
        self.assertEqual([a['level'] for a in warn], ['warning', 'warning', 'warning'])
        crit = alerts.detect_alerts(procs, {}, {10: 5 * G, 11: 5 * G, 12: 512 * M})
        self.assertEqual([a['level'] for a in crit[:2]], ['critical', 'critical'])

        # warning 级 _summary 展示
        ps_ext = PS + ' 359 102400 10.0 1-00:00:00 /System/Library/Support/fseventsd\n'
        def fake_run(cmd, **kw):
            if cmd[0] == 'sysctl': return mock.Mock(stdout=SYSCTL)
            if cmd[0] == 'vm_stat': return mock.Mock(stdout=VM)
            if cmd[0] == 'ps': return mock.Mock(stdout=ARGS if 'args=' in cmd[-1] else ps_ext)
            if cmd[0] == 'top': return mock.Mock(stdout='PID MEM\n359 3G\n')
            raise AssertionError(cmd)
        with mock.patch.object(p.subprocess, 'run', side_effect=fake_run):
            self.assertTrue(p.refresh(100))
        snap = p.snapshot(100)
        self.assertEqual(snap['level'], 'warning')
        self.assertIn('fseventsd 占 3.0G', snap['summary'])

    def test_mirror_perf_probes_fseventsd_and_finder_via_top(self):
        ps_ext = PS + ' 359 102400 90.0 10-00:00:00 /System/Library/Support/fseventsd\n'
        ps_ext += ' 43639 51200 10.0 5-00:00:00 /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder\n'
        top_out = 'PID   MEM\n359   22G+\n43639 111G\n'

        def fake_run(cmd, **kw):
            if cmd[0] == 'sysctl':
                return mock.Mock(stdout=SYSCTL)
            if cmd[0] == 'vm_stat':
                return mock.Mock(stdout=VM)
            if cmd[0] == 'ps':
                return mock.Mock(stdout=ARGS if 'args=' in cmd[-1] else ps_ext)
            if cmd[0] == 'top':
                return mock.Mock(stdout=top_out)
            raise AssertionError(f'unexpected cmd: {cmd}')

        with mock.patch.object(p.subprocess, 'run', side_effect=fake_run):
            self.assertTrue(p.refresh(100))
        snap = p.snapshot(100)
        self.assertEqual(snap['level'], 'critical')
        self.assertIn('Finder 占 111.0G', snap['summary'])
        self.assertEqual((snap['largest']['name'], snap['largest']['memory']), ('Finder', 111 * G))
        self.assertEqual([a['kind'] for a in snap['alerts']], ['finder', 'fseventsd'])

    def test_ios_cert_status_states(self):
        import json, os, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            p_file = Path(td) / 'ios.json'
            now = 1_800_000_000.0
            with mock.patch.dict(os.environ, {'TOWER_IOS_REINSTALL_STATE': str(p_file)}):
                # 文件不存在 -> unknown
                self.assertEqual(alerts.ios_cert_status(now)['status'], 'unknown')
                # 旧记录只有装机时间：重装不会续签，按它估会报多，宁可说没记录
                p_file.write_text(json.dumps({'dev1': now - 60}), encoding='utf-8')
                self.assertEqual(alerts.ios_cert_status(now)['status'], 'unknown')

                def left(days, more=None):   # 刚刚才装，签名还剩 days 天
                    p_file.write_text(json.dumps({'dev1': now - 60, 'expires': {'dev1': now + days * 86400, **(more or {})}}), encoding='utf-8')
                # 正常（剩余 2.1 天）-> 不触发告警
                left(2.1)
                s = alerts.ios_cert_status(now)
                self.assertEqual((s['status'], s['left_days'], s['label']), ('ok', 2.1, '剩余 2.1 天'))
                self.assertEqual(alerts.detect_alerts([], {}, {}, s), [])
                # 临界（刚好剩余 2.0 天）-> soon + critical 告警（右下角亮 ! 感叹号）
                left(2.0, {'pad': now + 5 * 86400})   # 多台取最早到期的
                s = alerts.ios_cert_status(now)
                self.assertEqual(s['status'], 'soon')
                a = alerts.detect_alerts([], {}, {}, s)
                self.assertEqual(len(a), 1)
                self.assertEqual((a[0]['kind'], a[0]['level']), ('ios_cert', 'critical'))
                self.assertIn('仅剩 2.0 天', a[0]['text'])
                # 已过期 -> expired + critical 告警
                left(-0.5)
                s_exp = alerts.ios_cert_status(now)
                self.assertEqual(s_exp['status'], 'expired')
                self.assertEqual(alerts.detect_alerts([], {}, {}, s_exp)[0]['level'], 'critical')
                # 正在续签中 -> 不再告警
                s_run = alerts.ios_cert_status(now, [{'pid': 99}], {99: 'python3 skills/central-hub/scripts/ios_reinstall.py --force'})
                self.assertEqual((s_run['status'], s_run['running'], s_run['label']), ('running', True, '续签重装中…'))
                self.assertEqual(alerts.detect_alerts([], {}, {}, s_run), [])

                # 分设备独立状态：1 台成功 + 2 台失败 -> partial，不把成功那台判死；单台 --device 运行只标对应那台
                p_file.write_text(json.dumps({
                    'expires': {'DEV-A': now + 6.5 * 86400, 'DEV-B': now + 3.2 * 86400},
                    'devices': {
                        'DEV-A': {'name': 'Phone-A', 'status': 'ok', 'error': '', 'expires_at': now + 6.5 * 86400},
                        'DEV-B': {'name': 'Phone-B', 'status': 'failed', 'error': '设备锁屏', 'expires_at': now + 3.2 * 86400},
                        'DEV-C': {'name': 'Tablet-C', 'status': 'failed', 'error': '未连网'},
                    },
                }), encoding='utf-8')
                s_part = alerts.ios_cert_status(now)
                self.assertEqual((s_part['status'], s_part['label']), ('partial', '1/3 台正常 · 2 台失败'))
                by_id = {d['udid']: d for d in s_part['devices']}
                self.assertEqual((by_id['DEV-A']['status'], by_id['DEV-A']['error']), ('ok', ''))
                self.assertEqual((by_id['DEV-B']['status'], by_id['DEV-B']['error']), ('failed', '设备锁屏'))
                self.assertEqual((by_id['DEV-C']['status'], by_id['DEV-C']['error']), ('failed', '未连网'))

                s_one = alerts.ios_cert_status(now, [{'pid': 100}], {100: 'python3 skills/central-hub/scripts/ios_reinstall.py --force --device DEV-C'})
                by_id2 = {d['udid']: d for d in s_one['devices']}
                self.assertEqual(s_one['running_device'], 'DEV-C')
                self.assertFalse(by_id2['DEV-A']['running'])
                self.assertTrue(by_id2['DEV-C']['running'])


if __name__ == '__main__':
    unittest.main()
