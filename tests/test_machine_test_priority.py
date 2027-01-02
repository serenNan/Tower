import json
import os
import re
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.tools import priority_pytest as probe

from tower_app.features.coordination import heavy_gate as gate
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, priority


COMMAND = '''
from tower_app.features.coordination import heavy_gate as gate
import sys, time
leases = gate.acquire(gate.budget.lock_dir(), False, 15, poll=.015,
                      loadavg=lambda: (0,), notify=lambda msg: print(msg, flush=True))
print('got', time.time_ns(), flush=True)
sys.stdin.readline()
gate.release(leases)
'''


class IsolatedTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ledger = self.root / 'tasks.json'
        self.enterContext(patch.dict(os.environ, {
            'TOWER_TEST_LOCK_DIR': str(self.root), 'TOWER_TEST_MODE_FILE': str(self.root / 'mode'),
            'TOWER_TASKS_FILE': str(self.ledger),
            'TOWER_TEST_HUB': 'personal', 'TOWER_TEST_LOG': str(self.root / 'log'),
        }))
        for key in ('QUEUE_START', 'RUN_ID', 'PARENT_TICKET', 'WRAPPED_SOLO', 'UNTHROTTLED', 'TICKET', 'URGENT', 'NESTED'):
            os.environ.pop('TOWER_TEST_' + key, None)
        os.environ.pop('HERDR_PANE_ID', None)  # 这里同时起多份，不受「一个会话一份」限制


class WrapperTests(IsolatedTests):
    def test_wrapper_observes_waiting_work(self):
        marker = budget.try_lock(self.root / 'work-waiting-start.lock', shared=True)
        self.addCleanup(os.close, marker)
        messages = []
        with self.assertRaises(gate.GateTimeout):
            gate.acquire(self.root, False, 0, loadavg=lambda: (0,), notify=messages.append, per_case=True)
        self.assertIn('正在让工作测试先跑', messages[0])


class PriorityTests(IsolatedTests):
    def setUp(self):
        super().setUp()
        self.personal = priority.Wait('personal')
        self.cases = priority.Wait('personal', cases=True)
        self.work = priority.Wait('work')
        self.addCleanup(self.work.close)

    def child(self, hub, code=COMMAND):
        proc = subprocess.Popen([sys.executable, '-c', code], text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                env=dict(os.environ, TOWER_TEST_HUB=hub))
        def cleanup():
            if proc.poll() is None:
                proc.kill()
            proc.wait(5)
            proc.stdin.close()
            proc.stdout.close()
        self.addCleanup(cleanup)
        return proc

    def line(self, proc):
        self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
        line = proc.stdout.readline().strip()
        self.assertTrue(line, proc.poll())
        return line

    def finish(self, proc):
        proc.stdin.write('\n')
        proc.stdin.close()
        self.assertEqual(proc.wait(5), 0)

    def hold(self, leases):
        self.assertIsNotNone(leases)
        self.addCleanup(gate.release, leases)
        return leases

    def test_command_order_ten_times(self):
        self.hold(budget.try_command(self.root, False, self.personal))
        for attempt in range(10):
            with self.subTest(attempt=attempt):
                full = self.hold(budget.try_command(self.root, False, self.personal))
                work = self.child('work')
                self.assertIn('排队', self.line(work))
                personal = self.child('personal')
                self.assertIn('正在让工作测试先跑', self.line(personal))
                gate.release(full)
                full.clear()
                self.assertTrue(self.line(work).startswith('got '))
                self.assertIn('占用', self.line(personal))
                self.finish(work)
                self.assertTrue(self.line(personal).startswith('got '))
                self.finish(personal)

    def test_extra_start_not_extra_execution_or_inversion(self):
        for hub in ('personal', 'work'):
            proc = self.child(hub, '''
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, priority
ticket, held, count = budget.reserve_workers(8, wait=priority.Wait())
print(count, flush=True)
input()
''')
            self.assertEqual(int(self.line(proc)), 2 if hub == 'personal' else 1)
        self.assertIsNone(budget.reserve_workers(1, wait=self.work))
        first = self.hold(budget.try_case(False, False, self.cases))
        self.hold(budget.try_case(False, False, self.cases))
        self.assertIsNone(budget.try_case(False, False, self.work))
        self.assertEqual(budget.status(), dict(limit=2, used=2, reserved=3))
        self.assertIsNone(budget.try_acquire())
        gate.release(first)
        first.clear()
        self.assertIsNone(budget.try_case(False, False, self.cases))
        self.hold(budget.try_case(False, False, self.work))
        self.assertEqual(budget.status()['used'], 2)

    def test_kill_removes_marker(self):
        solo = budget.try_solo(self.root)
        self.addCleanup(os.close, solo)
        proc = self.child('work', COMMAND.replace('lock_dir(), False', 'lock_dir(), True'))
        self.assertIn('排队', self.line(proc))
        self.assertIsNone(budget.try_command(self.root, False, self.personal))
        os.kill(proc.pid, 9)
        self.assertEqual(proc.wait(5), -9)
        self.hold(budget.try_command(self.root, False, self.personal))

    def test_start_and_cumulative_case_limits(self):
        with patch.object(priority, 'MAX_YIELD', .04):
            first = self.hold(budget.try_case(False, False, self.cases))
            self.hold(budget.try_case(False, False, self.cases))
            work = self.child('work', '''
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, priority
wait = priority.Wait(cases=True)
assert budget.try_case(False, False, wait) is None
print('waiting', flush=True)
input()
''')
            self.assertEqual(self.line(work), 'waiting')
            gate.release(first)
            first.clear()
            self.assertIsNone(budget.try_case(False, False, self.cases))
            time.sleep(.05)
            gate.release(budget.try_case(False, False, self.cases))
            gate.release(budget.try_case(False, False, self.cases))
            with patch.dict(os.environ, TOWER_TEST_QUEUE_START=str(time.monotonic() - 1)):
                self.hold(budget.try_command(self.root, False, priority.Wait()))
            self.finish(work)

    def test_start_limit_while_work_keeps_waiting(self):
        solo = budget.try_solo(self.root)
        self.addCleanup(os.close, solo)
        work = self.child('work', COMMAND.replace('lock_dir(), False', 'lock_dir(), True'))
        self.assertIn('排队', self.line(work))
        personal = self.child('personal', 'from tower_app.features.coordination.machine_tests.tower_machine_tests '
                              'import priority\npriority.MAX_YIELD = .1\n' + COMMAND)
        self.assertIn(priority.NOTICE, self.line(personal))
        self.assertTrue(self.line(personal).startswith('got '))
        self.assertIsNone(work.poll())
        self.finish(personal)

    def test_eight_lanes_is_absolute_maximum(self):
        budget.set_limit(8)
        _, leases, count = budget.reserve_workers(8, wait=self.personal)
        for fd in leases:
            self.addCleanup(os.close, fd)
        self.assertEqual(count, 8)
        self.assertIsNone(budget.reserve_workers(1, wait=self.work))
        self.assertEqual(budget.status()['reserved'], 8)

    def test_timeout_and_wrapper_log(self):
        with patch.dict(os.environ, TOWER_TEST_HUB='work'):
            with self.assertRaises(gate.GateTimeout):
                gate.acquire(self.root, False, 0, loadavg=lambda: (99,))
        with patch.object(gate, '_run', return_value=0) as run:
            self.assertEqual(gate.main(['pytest']), 0)
            self.assertIn('TOWER_TEST_QUEUE_START', run.call_args.args[1])
        self.assertEqual((self.root / 'log').read_text().count('hub=personal yielded=0.000s cmd='), 2)

    def test_legacy_lease_counts(self):
        proc = self.child('work', '''
import fcntl, os
from pathlib import Path
held = [(Path(os.environ['TOWER_TEST_LOCK_DIR']) / name).open('a')
        for name in ('worker-7.lock', 'slot-7.lock')]
for stream in held:
    fcntl.flock(stream, fcntl.LOCK_SH)
print('ready', flush=True)
input()
''')
        self.assertEqual(self.line(proc), 'ready')
        self.hold(budget.try_command(self.root, False, self.personal))
        self.assertIsNone(budget.try_command(self.root, False, self.work))
        self.assertEqual(budget.status(), dict(limit=2, used=2, reserved=2))

    def test_hub(self):
        os.environ['HERDR_PANE_ID'] = 'fake'
        self.ledger.write_text(json.dumps({'tasks': [dict(pane='fake', state='running', hub='work')]}))
        self.assertEqual(priority.resolve_hub(), 'personal')
        os.environ['TOWER_TEST_HUB'] = 'invalid'
        with patch.object(Path, 'cwd', return_value=Path.home() / 'Projects/Tower/.claude/worktrees/x'):
            self.assertEqual(priority.resolve_hub(), 'work')
            self.ledger.write_text('{')
            with self.assertLogs(level='WARNING'):
                self.assertEqual(priority.resolve_hub(), 'personal')
            self.ledger.write_text(json.dumps({'tasks': [dict(pane='fake', state='closed', hub='work')]}))
            self.assertEqual(priority.resolve_hub(), 'personal')
        with patch.object(Path, 'cwd', side_effect=OSError):
            with self.assertLogs(level='WARNING'):
                self.assertEqual(priority.resolve_hub(), 'work')

    def test_work_marked_case_precedes_next_personal_shared_holder(self):
        first = self.hold(budget.try_case(False, True, self.cases))
        second = self.hold(budget.try_case(False, True, self.cases))
        work = self.child('work', '''
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, priority
wait = priority.Wait(cases=True)
while True:
    leases = budget.try_case(True, False, wait)
    print('got' if leases else 'waiting', flush=True)
    input()
    if leases:
        break
''')
        self.assertEqual(self.line(work), 'waiting')
        gate.release(first)
        first.clear()
        self.assertEqual(budget.status()['used'], 1)
        replacement = budget.try_case(False, True, self.cases)
        if replacement:
            self.addCleanup(gate.release, replacement)
        self.assertIsNone(replacement, '个人用例续占了工作用例正在等待的共享锁')
        gate.release(second)
        second.clear()
        self.assertIsNone(budget.try_case(False, True, self.cases))
        work.stdin.write('\n')
        work.stdin.flush()
        self.assertEqual(self.line(work), 'got')
        self.finish(work)
        self.hold(budget.try_case(False, True, self.cases))

    def test_nested_marked_work_precedes_personal_solo_renewal(self):
        order = self.root / 'order'
        personal = probe.launch(self, 'personal', probe.PERSONAL, solo=True)
        probe.until(personal, order.exists)
        work = probe.launch(self, 'work', probe.WORK, nested=True)
        probe.until(work, lambda: priority._waiting(self.root, 'case'))
        self.assertEqual(budget.status()['used'], 2)
        (self.root / 'release').touch()
        for proc, output in (work, personal):
            self.assertEqual(proc.wait(60), 0, output.read_text())
        self.assertEqual(order.read_text().splitlines(), ['personal0', 'work', 'personal1', 'personal2'])
        self.assertFalse(priority._waiting(self.root, 'case'))

    def test_direct_xdist_shares_yield_log_id(self):
        marker = budget.try_lock(self.root / 'work-waiting-start.lock', shared=True)
        try:
            proc, output = probe.launch(self, 'personal', probe.DIRECT, distributed=True)
            probe.until((proc, output), lambda: priority.NOTICE in output.read_text())
        finally:
            os.close(marker)
        self.assertEqual(proc.wait(60), 0, output.read_text())
        log = self.root / 'log'
        self.assertTrue(log.exists(), '直启 pytest 让步未记录日志')
        rows = re.findall(r'\[([^]]+)\] pytest phase=(start|case) waited=([\d.]+)s '
                          r'hub=personal yielded=([\d.]+)s', log.read_text())
        self.assertEqual([row[1] for row in rows], ['start', 'case'])
        self.assertEqual(rows[0][0], rows[1][0])
        self.assertTrue(all(float(row[2]) >= float(row[3]) > 0 for row in rows))

    def test_wrapper_and_plugin_have_one_start_and_limit(self):
        result = subprocess.run([probe.interpreter(), '-c', probe.CLOCK], timeout=60,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = (self.root / 'log').read_text()
        self.assertEqual(re.findall(r'yielded=([\d.]+)s', lines), ['0.000', '2.000', '0.250'])
        self.assertEqual(len(set(re.findall(r'\[([^]]+)\]', lines))), 1)

    def test_personal_parent_does_not_defer_or_take_another_slot(self):
        self.hold(budget.try_command(self.root, False, self.personal))
        self.hold(budget.try_case(False, False, self.cases))
        self.assertIsNone(budget.try_case(False, False, self.work))
        fd = budget.try_nested_office(self.cases)
        self.assertIsNotNone(fd)
        self.addCleanup(os.close, fd)
        self.assertEqual(budget.status()['used'], 2)

    def test_nested_office_timeout_releases_marker(self):
        self.hold(budget.try_case(False, True, self.cases))
        result = subprocess.run([probe.interpreter(), '-c', probe.TIMEOUT], timeout=60,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
