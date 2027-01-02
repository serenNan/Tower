import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.coordination import heavy_gate as gate
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, night_boost


def at(hour, minute=0):
    return time.struct_time((2026, 12, 15, hour, minute, 0, 0, 349, 0))


class WindowTests(unittest.TestCase):
    def test_night_window_boundaries(self):
        for hour, want in [(2, False), (3, True), (4, True), (6, True), (7, False), (13, False)]:
            self.assertEqual(night_boost.in_window(at(hour)), want, hour)
        self.assertFalse(night_boost.in_window(at(7, 0)))
        self.assertTrue(night_boost.in_window(at(6, 59)))


class IdleTests(unittest.TestCase):
    SAMPLE = '    | |     "HIDIdleTime" = 85619633458\n'

    def test_parses_nanoseconds(self):
        self.assertAlmostEqual(night_boost.idle_seconds(self.SAMPLE), 85.6, places=1)

    def test_unreadable_or_missing_is_unknown(self):
        for raw in ('', None, 'no idle here', '"HIDIdleTime" = notanumber'):
            self.assertIsNone(night_boost.idle_seconds(raw), raw)

    def test_probe_uses_full_path_and_checks_exit_code(self):
        seen = []

        def read(argv):
            seen.append(list(argv))
            return self.SAMPLE

        with mock.patch.object(night_boost, 'in_window', return_value=True):
            self.assertAlmostEqual(night_boost.probe(read=read), 85.6, places=1)
        self.assertEqual(seen[0], ['/usr/sbin/ioreg', '-r', '-c', 'IOHIDSystem', '-d', '1'])

    def test_probe_skipped_outside_window(self):
        called = mock.Mock(return_value=self.SAMPLE)
        with mock.patch.object(night_boost, 'in_window', return_value=False):
            self.assertIsNone(night_boost.probe(read=called))
        called.assert_not_called()

    def test_probe_failure_is_unknown(self):
        def boom(_argv):
            raise OSError('ioreg 退出码 1')

        with mock.patch.object(night_boost, 'in_window', return_value=True):
            self.assertIsNone(night_boost.probe(read=boom))

        def empty(argv):
            if argv is night_boost.IOREG:
                return ''
            raise AssertionError(argv)

        with mock.patch.object(night_boost, 'in_window', return_value=True):
            self.assertIsNone(night_boost.probe(read=empty))


class EligibleTests(unittest.TestCase):
    def test_needs_all_three(self):
        self.assertTrue(night_boost.eligible(at(4), 600))
        self.assertFalse(night_boost.eligible(at(4), 599.9))
        self.assertFalse(night_boost.eligible(at(4), None))
        self.assertFalse(night_boost.eligible(at(13), 3600))

    def test_request_needs_explicit_flag(self):
        self.assertFalse(night_boost.requested({}))
        self.assertFalse(night_boost.requested({'TOWER_TEST_UNTHROTTLED': '0'}))
        self.assertFalse(night_boost.requested({'TOWER_TEST_UNTHROTTLED': 'yes'}))
        self.assertTrue(night_boost.requested({'TOWER_TEST_UNTHROTTLED': '1'}))


class TreeTests(unittest.TestCase):
    TABLE = '  10   1\n  11  10\n  12  11\n  99   1\n  13  99\n'

    def test_tree_collects_descendants_only(self):
        self.assertEqual(
            sorted(night_boost.process_tree(10, run=lambda _argv: self.TABLE)),
            ['10', '11', '12'])
        self.assertEqual(night_boost.process_tree(99, run=lambda _argv: self.TABLE), ['99', '13'])

    def test_demote_uses_renice_on_tree(self):
        seen = []

        def run(argv):
            if list(argv) == list(night_boost.PS):
                return self.TABLE
            seen.append(list(argv))
            return ''

        logs = []
        self.assertTrue(night_boost.demote(10, run=run, log=logs.append))
        self.assertEqual(seen[0][:4], ['renice', '15', '-p', '10'])
        self.assertEqual(sorted(seen[0][3:]), ['10', '11', '12'])
        self.assertTrue(all(isinstance(arg, str) for arg in seen[0]))
        self.assertIn('demoted', logs[0])

    def test_demote_failure_is_recorded_not_raised(self):
        def boom(_argv):
            raise OSError('renice 失败')

        logs = []
        self.assertFalse(night_boost.demote(10, run=boom, log=logs.append))
        self.assertIn('demote failed', logs[0])
        self.assertFalse(night_boost.demote(None, run=boom))


class BoostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {
            'TOWER_TEST_MODE_FILE': str(self.dir / 'shared-mode'),
            'TOWER_TEST_BOOST_ROOT': str(self.dir / 'boost'),
        }))
        (self.dir / 'shared-mode').write_text('2')

    def test_private_mode_starts_boosted_and_leaves_shared_alone(self):
        boost = night_boost.start(2, interval=3600)
        self.addCleanup(boost.stop)
        self.assertEqual(Path(boost.env()['TOWER_TEST_MODE_FILE']).read_text(), '8')
        self.assertEqual((self.dir / 'shared-mode').read_text(), '2')
        self.assertNotEqual(boost.env()['TOWER_TEST_MODE_FILE'], str(self.dir / 'shared-mode'))
        self.assertEqual(set(boost.env()), {'TOWER_TEST_MODE_FILE'})

    def test_check_releases_to_ordinary_limit(self):
        released = []
        boost = night_boost.start(2, interval=3600, check=lambda: False, on_release=lambda: released.append(1))
        self.addCleanup(boost.stop)
        self.assertFalse(boost.check())
        self.assertTrue(boost.released)
        self.assertEqual(Path(boost.env()['TOWER_TEST_MODE_FILE']).read_text(), '2')
        self.assertEqual(released, [1])

    def test_release_write_failure_removes_private_mode(self):
        boost = night_boost.start(2, interval=3600, check=lambda: True)
        self.addCleanup(boost.stop)
        with mock.patch.object(night_boost, 'write_limit', side_effect=OSError('disk full')):
            boost.release('写不回去')
        self.assertTrue(boost.released)
        self.assertFalse(boost.mode.exists())

    def test_start_failure_returns_none_and_cleans(self):
        with mock.patch.object(night_boost, 'write_limit', side_effect=OSError('readonly')):
            self.assertIsNone(night_boost.start(2, interval=3600, check=lambda: True))
        leftover = list((self.dir / 'boost').glob('*')) if (self.dir / 'boost').exists() else []
        self.assertEqual(leftover, [])

    def test_mkdir_failure_returns_none(self):
        logs = []
        with mock.patch.object(night_boost.Path, 'mkdir', side_effect=OSError('readonly fs')):
            self.assertIsNone(night_boost.start(2, interval=3600, check=lambda: True, log=logs.append))
        self.assertIn('boost dir unavailable', logs[0])

    def test_mkdtemp_failure_returns_none(self):
        logs = []
        with mock.patch.object(night_boost.tempfile, 'mkdtemp', side_effect=OSError('no space')):
            self.assertIsNone(night_boost.start(2, interval=3600, check=lambda: True, log=logs.append))
        self.assertIn('boost dir unavailable', logs[0])

    def test_probe_decode_failure_is_unknown(self):
        def bad(_argv):
            raise UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start byte')

        with mock.patch.object(night_boost, 'in_window', return_value=True):
            self.assertIsNone(night_boost.probe(read=bad))

    def test_release_after_stop_does_not_recreate_dir(self):
        boost = night_boost.start(2, interval=3600, check=lambda: True)
        directory = boost.directory
        boost.release('先写回一次')
        boost.stop()
        boost.release('探测回来再写')
        self.assertFalse(directory.exists())

    def test_watcher_releases_when_idle_breaks(self):
        boost = night_boost.start(4, interval=.01, check=lambda: False)
        self.addCleanup(boost.stop)
        deadline = time.monotonic() + 5
        mode = Path(boost.env()['TOWER_TEST_MODE_FILE'])
        while mode.read_text() != '4' and time.monotonic() < deadline:  # 先置标志后写文件，等文件才不抢跑
            time.sleep(.02)
        self.assertTrue(boost.released)
        self.assertEqual(mode.read_text(), '4')

    def test_stop_removes_private_dir(self):
        boost = night_boost.start(2, interval=3600)
        root = Path(boost.env()['TOWER_TEST_MODE_FILE']).parent
        self.assertTrue(root.is_dir())
        boost.stop()
        boost.stop()
        self.assertFalse(root.exists())


class GateBoostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {
            'TOWER_TEST_LOCK_DIR': str(self.dir / 'locks'),
            'TOWER_TEST_MODE_FILE': str(self.dir / 'mode'),
            'TOWER_TEST_LOG': str(self.dir / 't.log'),
            'TOWER_TEST_BOOST_ROOT': str(self.dir / 'boost'),
            'TOWER_TEST_UNTHROTTLED': '1',
            'TOWER_TEST_HUB': 'personal',
            'TOWER_TASKS_FILE': str(self.dir / 'tasks.json'),
        }))

    def capture(self, probe, argv=None):
        seen = []

        def fake_run(command, env, fds, slot=None):
            mode = Path(env['TOWER_TEST_MODE_FILE'])
            seen.append((list(command), dict(env), mode.read_text() if mode.exists() else None))
            if slot is not None:
                slot['pid'] = 4242
            return 0

        with mock.patch.object(gate, '_run', side_effect=fake_run), \
                mock.patch.object(gate.night_boost, 'eligible', side_effect=lambda: probe.pop(0)) as eligible, \
                mock.patch.object(gate.night_boost, 'demote', return_value=True) as demote:
            rc = gate.main(argv or ['pytest', '-n', '8', '-q'])
        return rc, seen, demote

    def test_boosted_run_keeps_requested_workers_without_taskpolicy(self):
        rc, seen, _ = self.capture([True, True])
        self.assertEqual(rc, 0)
        command, env, limit = seen[0]
        self.assertEqual(command, ['pytest', '-n', '8', '-q'])
        self.assertEqual(limit, '8')
        self.assertNotEqual(env['TOWER_TEST_MODE_FILE'], str(self.dir / 'mode'))

    def test_boosted_run_caps_workers_at_eight(self):
        _, seen, _ = self.capture([True, True], ['python3', '-m', 'pytest', '-n', 'auto'])
        self.assertEqual(seen[0][0], ['python3', '-m', 'pytest', '-n', '8'])

    def test_unboosted_run_keeps_dynamic_budget_and_wraps(self):
        rc, seen, _ = self.capture([False], ['pytest', '-n', '8'])
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0][0], ['taskpolicy', '-b', 'nice', '-n', '15', 'pytest', '-n', '8'])
        self.assertEqual(seen[0][1]['TOWER_TEST_MODE_FILE'], str(self.dir / 'mode'))

    def test_unboosted_pytest_auto_is_left_to_budget(self):
        _, seen, _ = self.capture([False], ['pytest', '-n', 'auto'])
        self.assertEqual(seen[0][0], ['taskpolicy', '-b', 'nice', '-n', '15', 'pytest', '-n', 'auto'])

    def test_recheck_after_queue_falls_back_and_restores_mode_file(self):
        rc, seen, _ = self.capture([True, False])
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0][0], ['taskpolicy', '-b', 'nice', '-n', '15', 'pytest', '-n', '8', '-q'])
        self.assertEqual(seen[0][1]['TOWER_TEST_MODE_FILE'], str(self.dir / 'mode'))

    def test_without_flag_night_run_is_ordinary(self):
        with mock.patch.dict(os.environ, {'TOWER_TEST_UNTHROTTLED': '0'}):
            rc, seen, _ = self.capture([True])
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0][0][0], 'taskpolicy')
        self.assertEqual(seen[0][1]['TOWER_TEST_MODE_FILE'], str(self.dir / 'mode'))

    def test_global_mode_file_untouched(self):
        self.capture([True, True])
        self.assertFalse((self.dir / 'mode').exists())
        self.assertEqual(budget.status()['limit'], 2)

    def test_boost_cleanup_after_run(self):
        self.capture([True, True])
        leftover = list((self.dir / 'boost').glob('*')) if (self.dir / 'boost').exists() else []
        self.assertEqual(leftover, [])

    def test_queue_timeout_leaves_no_boost_dir(self):
        with mock.patch.object(gate, 'acquire', side_effect=gate.GateTimeout('x')), \
                mock.patch.object(gate.night_boost, 'eligible', return_value=True), \
                mock.patch('sys.stderr'):
            self.assertEqual(gate.main(['pytest']), 75)
        self.assertFalse((self.dir / 'boost').exists())

    def test_release_demotes_running_child_tree(self):
        state, boost_box = {'idle': True}, {}

        def fake_run(command, env, fds, slot=None):
            if slot is not None:
                slot['pid'] = 4242
            # 运行中空闲被打断：看门线程会把额度写回并降回优先级。
            state['idle'] = False
            boost_box['boost'].check()
            return 0

        def fake_start(ordinary, **kwargs):
            boost = gate.night_boost.Boost(ordinary, self.dir / 'boost' / 'fake', 3600,
                                           lambda: state['idle'], **kwargs)
            boost_box['boost'] = boost
            return boost

        with mock.patch.object(gate, '_run', side_effect=fake_run), \
                mock.patch.object(gate.night_boost, 'eligible', return_value=True), \
                mock.patch.object(gate.night_boost, 'start', side_effect=fake_start), \
                mock.patch.object(gate.night_boost, 'demote', return_value=True) as demote:
            self.assertEqual(gate.main(['pytest']), 0)
        self.assertTrue(boost_box['boost'].released)
        demote.assert_called_once()
        self.assertEqual(demote.call_args[0][0], 4242)

    def test_non_pytest_command_never_boosts(self):
        probe = mock.Mock(return_value=True)
        with mock.patch.object(gate.night_boost, 'eligible', probe), \
                mock.patch.object(gate, '_run', return_value=0) as run:
            gate.main([sys.executable, '-c', 'pass'])
        self.assertEqual(run.call_args[0][0], ['taskpolicy', '-b', 'nice', '-n', '15', sys.executable, '-c', 'pass'])
        probe.assert_not_called()


if __name__ == '__main__':
    unittest.main()
