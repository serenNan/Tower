import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tower_app.remote_test import policy, runner


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job = Mock()
        self.job.__enter__ = Mock(return_value=self.job)
        self.job.__exit__ = Mock(return_value=False)

    def run_job(self, **kw):
        with patch.object(runner, "SingleRun", return_value=nullcontext()), \
             patch.object(runner, "WinJob", return_value=self.job):
            return runner.run("tests.example", self.root, self.root, **kw)

    def test_single_run_retries_transient_lock_contention(self):
        fake_msvcrt = SimpleNamespace(LK_NBLCK=1, LK_UNLCK=2,
                                      locking=Mock(side_effect=[OSError("busy"), None, None]))
        with patch.dict(sys.modules, {"msvcrt": fake_msvcrt}), \
             patch.object(runner.time, "sleep") as sleep:
            with runner.SingleRun(self.root):
                pass
        self.assertEqual(fake_msvcrt.locking.call_count, 3)
        sleep.assert_called_once_with(0.01)

    def test_single_run_rejects_sustained_lock_contention_and_closes_file(self):
        fake_msvcrt = SimpleNamespace(LK_NBLCK=1, LK_UNLCK=2,
                                      locking=Mock(side_effect=OSError("busy")))
        run = runner.SingleRun(self.root)
        with patch.dict(sys.modules, {"msvcrt": fake_msvcrt}), \
             patch.object(runner.time, "sleep") as sleep:
            with self.assertRaisesRegex(ValueError, "另一个测试"):
                run.__enter__()
        self.assertEqual(fake_msvcrt.locking.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(run.file.closed)

    def test_nodeid_path_is_preserved_for_pytest(self):
        self.assertEqual(runner.pytest_target("tests/test_x.py::Suite::case"),
                         "tests/test_x.py::Suite::case")
        self.assertEqual(runner.pytest_target("tests.example"), "tests/example.py")

    def test_disabled_refuses_to_spawn(self):
        with self.assertRaises(ValueError):
            self.run_job()
        self.job.spawn.assert_not_called()

    def test_cancel_generation_terminates_inflight_tree(self):
        policy.update(self.root, enabled=True)
        self.job.poll.return_value = None
        def stop(_):
            policy.update(self.root, stop=True)
        with patch.object(runner.time, "sleep", side_effect=stop):
            result = self.run_job()
        self.assertEqual(result["reason"], "用户立即停止")
        self.job.stop.assert_called_once()
        self.assertEqual(result["exit_code"], 125)
        self.assertFalse((self.root / "active.json").exists())

    def test_disable_drains_current_task_and_cpu_updates(self):
        policy.update(self.root, enabled=True)
        self.job.poll.side_effect = [None, None, 0]
        with patch.object(runner.time, "sleep", side_effect=lambda _: policy.update(
                self.root, enabled=False, cpu_percent=30)):
            result = self.run_job()
        self.assertEqual(result["exit_code"], 0)
        self.job.set_cpu.assert_called_with(30)
        self.job.stop.assert_not_called()

    def test_logs_are_streamed_and_return_code_preserved(self):
        policy.update(self.root, enabled=True)
        def spawned(args, cwd, env, log):
            Path(log).write_bytes("中文失败\n".encode())
            self.assertEqual(env["PYTHONUTF8"], "1")
            self.assertTrue(Path(env["HOME"]).is_relative_to(self.root))
        self.job.spawn.side_effect = spawned
        self.job.poll.return_value = 1
        chunks = []
        result = self.run_job(emit=chunks.append)
        self.assertEqual(b"".join(chunks).decode(), "中文失败\n")
        self.assertEqual(result["exit_code"], 1)
