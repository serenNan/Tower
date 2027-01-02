import fcntl
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.coordination import heavy_gate as gate


class ClampTests(unittest.TestCase):
    def test_caps_worker_counts(self):
        cases = {
            ('pytest', '-n', '8', 'tests'): ['pytest', '-n', '2', 'tests'],
            ('pytest', '-n', 'auto'): ['pytest', '-n', '2'],
            ('pytest', '-n4'): ['pytest', '-n2'],
            ('pytest', '--numprocesses', 'logical'): ['pytest', '--numprocesses', '2'],
            ('pytest', '--numprocesses=6'): ['pytest', '--numprocesses=2'],
            ('pytest', '-n', '1', '-x'): ['pytest', '-n', '1', '-x'],
            ('pytest', '-q'): ['pytest', '-q'],
        }
        for argv, want in cases.items():
            self.assertEqual(gate.clamp_workers(list(argv)), want, argv)

    def test_only_pytest_commands_are_touched(self):
        self.assertEqual(gate.clamp_workers(['make', '-n', '8']), ['make', '-n', '8'])
        self.assertEqual(gate.clamp_workers(['python3', '-m', 'pytest', '-n', '9']),
                         ['python3', '-m', 'pytest', '-n', '2'])

    def test_wrap_lowers_priority(self):
        self.assertEqual(gate.wrap(['pytest']), ['taskpolicy', '-b', 'nice', '-n', '15', 'pytest'])


class AcquireTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.enterContext(mock.patch.dict(os.environ, TOWER_TEST_MODE_FILE=str(self.dir / 'mode'),
                                         TOWER_TEST_HUB='personal', TOWER_TASKS_FILE=str(self.dir / 'tasks.json')))
        os.environ.pop('HERDR_PANE_ID', None)  # 同一进程里占多份，不受「一个会话一份」限制

    def tearDown(self):
        self.tmp.cleanup()

    def hold(self, name):
        fd = os.open(self.dir / name, os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)

    def test_third_run_waits_then_times_out(self):
        self.hold('slot-0.lock')
        self.hold('slot-1.lock')
        with self.assertRaises(gate.GateTimeout):
            gate.acquire(self.dir, solo=False, max_wait=0.3, poll=0.05, loadavg=lambda: (0, 0, 0))

    def test_free_slot_taken(self):
        self.hold('slot-0.lock')
        fds = gate.acquire(self.dir, solo=False, max_wait=1, poll=0.05, loadavg=lambda: (0, 0, 0))
        self.addCleanup(gate.release, fds)
        self.assertEqual(set(fds), {'slot-1.lock', 'worker-0.lock'})

    def test_shared_slots_follow_live_mode(self):
        mode = self.dir / 'mode'
        mode.write_text('4')
        running = [gate.acquire(self.dir, False, 0, loadavg=lambda: (0,)) for _ in range(4)]
        for leases in running:
            self.addCleanup(gate.release, leases)
        mode.write_text('2')
        for leases in running[:2]:
            gate.release(leases)
            leases.clear()
        with self.assertRaises(gate.GateTimeout):
            gate.acquire(self.dir, False, 0, loadavg=lambda: (0,))
        mode.write_text('8')
        gate.release(gate.acquire(self.dir, False, 0, loadavg=lambda: (0,)))

    def test_solo_waiter_does_not_hold_resource_while_cases_full(self):
        running = [gate.acquire(self.dir, False, 0, loadavg=lambda: (0,)) for _ in range(2)]
        for leases in running:
            self.addCleanup(gate.release, leases)
        def observe_wait(_message):
            probe = gate.budget.try_solo(self.dir)
            self.assertIsNotNone(probe, 'solo held by waiter while all case slots are occupied')
            os.close(probe)
        with self.assertRaises(gate.GateTimeout):
            gate.acquire(self.dir, True, 0, loadavg=lambda: (0,), notify=observe_wait)

    def test_solo_is_exclusive(self):
        self.hold('solo.lock')
        with self.assertRaises(gate.GateTimeout):
            gate.acquire(self.dir, solo=True, max_wait=0.3, poll=0.05, loadavg=lambda: (0, 0, 0))

    def test_high_load_waits(self):
        with self.assertRaises(gate.GateTimeout):
            gate.acquire(self.dir, solo=False, max_wait=0.3, poll=0.05, loadavg=lambda: (30, 0, 0))

    def test_released_slot_reusable(self):
        a = gate.acquire(self.dir, solo=False, max_wait=1, poll=0.05, loadavg=lambda: (0, 0, 0))
        b = gate.acquire(self.dir, solo=False, max_wait=1, poll=0.05, loadavg=lambda: (0, 0, 0))
        gate.release(a)
        c = gate.acquire(self.dir, solo=False, max_wait=1, poll=0.05, loadavg=lambda: (0, 0, 0))
        gate.release(b)
        gate.release(c)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {'TOWER_TEST_LOCK_DIR': self.tmp.name, 'TOWER_TEST_MODE_FILE': self.tmp.name + '/mode',
               'TOWER_TEST_LOG': self.tmp.name + '/t.log', 'TOWER_TEST_HUB': 'personal',
               'TOWER_TASKS_FILE': self.tmp.name + '/tasks.json'}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_runs_wrapped_and_passes_exit_code(self):
        rc = gate.main(['--', sys.executable, '-c', 'import sys; sys.exit(3)'])
        self.assertEqual(rc, 3)
        log = Path(self.tmp.name, 't.log').read_text()
        self.assertIn('rc=3', log)

    def test_command_sees_low_priority(self):
        out = Path(self.tmp.name, 'nice.txt')
        rc = gate.main([sys.executable, '-c', f'import os; open({str(out)!r},"w").write(str(os.getpriority(os.PRIO_PROCESS, 0)))'])
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(int(out.read_text()), 15)

    def test_signal_death_maps_to_128_plus_signal(self):
        rc = gate.main([sys.executable, '-c', 'import os,signal; os.kill(os.getpid(), signal.SIGKILL)'])
        self.assertEqual(rc, 128 + 9)

    def test_pytest_addopts_workers_capped(self):
        out = Path(self.tmp.name, 'env.txt')
        with mock.patch.dict(os.environ, {'PYTEST_ADDOPTS': '-q -n 8'}):
            gate.main([sys.executable, '-c',
                       f'import os; open({str(out)!r},"w").write(os.environ["PYTEST_ADDOPTS"])'])
        self.assertEqual(out.read_text(), '-q -n 1')

    def test_missing_command_is_usage_error(self):
        with mock.patch('sys.stderr'):
            self.assertEqual(gate.main([]), 2)

    def test_timeout_exit_code(self):
        with mock.patch.object(gate, 'acquire', side_effect=gate.GateTimeout('x')), mock.patch('sys.stderr'):
            self.assertEqual(gate.main(['true']), 75)


if __name__ == '__main__':
    unittest.main()
