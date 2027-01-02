import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_app.features.coordination.machine_tests.tower_machine_tests import budget
from tower_plugins.machine import mirror_perf_actions as actions

BUDGET = budget.__name__


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {
            'TOWER_TEST_LOCK_DIR': tmp.name,
            'TOWER_TEST_MODE_FILE': tmp.name + '/mode',
            'TOWER_PERF_ACTIONS_LOG': tmp.name + '/actions.log',
        }))

    def test_panel_persistence_and_validation(self):
        self.assertEqual(budget.status(), {'limit': 2, 'used': 0, 'reserved': 0})
        for limit in (8, 2, 4):
            self.assertEqual(actions.post({'action': 'test_mode', 'limit': limit})[0], 200)
            output = subprocess.check_output([sys.executable, '-c',
                f'import {BUDGET} as b; print(b.status()["limit"])'])
            self.assertEqual(int(output), limit)
        for invalid in [True, 4.0, '4', None, 6, []]:
            self.assertEqual(actions.post({'action': 'test_mode', 'limit': invalid})[0], 400)
        self.assertEqual(budget.status()['limit'], 4)

    def test_crash_releases_slot(self):
        p = subprocess.Popen([sys.executable, '-c',
            f'import {BUDGET} as b,time; fd=b.try_acquire(); print(fd,flush=True); time.sleep(30)'],
            stdout=subprocess.PIPE)
        try:
            self.assertGreaterEqual(int(p.stdout.readline()), 0)
            self.assertEqual(budget.status()['used'], 1)
        finally:
            p.kill()
            p.wait(5)
            p.stdout.close()
        self.assertEqual(budget.status()['used'], 0)

    def test_worker_startup_is_shared_separately_from_case_usage(self):
        budget.set_limit(4)
        _, leases, _ = budget.reserve_workers(8)
        self.addCleanup(lambda: [os.close(fd) for fd in leases])
        self.assertEqual(len(leases), 4)
        self.assertIsNone(budget.reserve_workers(8))
        self.assertEqual(budget.status(), {'limit': 4, 'used': 0, 'reserved': 4})
        budget.set_limit(2)
        os.close(leases.pop())
        self.assertIsNone(budget.reserve_workers(8))
        budget.set_limit(8)
        _, extra, _ = budget.reserve_workers(8)
        self.addCleanup(lambda: [os.close(fd) for fd in extra])
        self.assertEqual(len(extra), 5)
