"""tests/run_all.py：结果解析、模块筛选、汇总退出码。不真起子进程跑全量。"""
import io
import os
import unittest
from contextlib import redirect_stdout

from tests import run_all


def result(mod, secs=1.0, ran=3, fails=0, errs=0, skips=0, out=""):
    return {"module": mod, "seconds": secs, "cpu": secs / 2, "ran": ran, "failures": fails, "errors": errs,
            "skipped": skips, "out": out}


class ParseTest(unittest.TestCase):
    def test_ok_and_skipped(self):
        self.assertEqual(run_all.parse("\n----\nRan 5 tests in 0.1s\n\nOK (skipped=2)\n"), (5, 0, 0, 2))

    def test_failures_and_errors_with_ansi(self):
        out = "Ran 7 tests in 1s\n\n\x1b[31mFAILED\x1b[0m (failures=2, errors=1)\n"
        self.assertEqual(run_all.parse(out), (7, 2, 1, 0))

    def test_no_ran_line_means_collection_failure(self):
        self.assertEqual(run_all.parse("ImportError: boom\n")[0], -1)
        self.assertEqual(run_all.parse("")[0], -1)


class SpawnTest(unittest.TestCase):
    def test_runs_real_module_and_reports_cpu(self):
        out, cpu = run_all.spawn("tests.test_mirror_workbuddy_parse", dict(os.environ), 120)
        self.assertEqual(run_all.parse(out)[:2], (9, 0))
        self.assertGreater(cpu, 0)

    def test_timeout_kills_child(self):
        out, _ = run_all.spawn("tests.test_mirror_workbuddy_parse", dict(os.environ), 0)
        self.assertTrue(out.startswith("TIMEOUT"))


class ModulesTest(unittest.TestCase):
    def test_filter_by_substring_and_sorted(self):
        mods = run_all.modules(["test_run_all"])
        self.assertEqual(mods, ["tests.test_run_all"])
        everything = run_all.modules([])
        self.assertEqual(everything, sorted(everything))
        self.assertNotIn("tests.run_all", everything)  # runner 自己不是测试模块
        self.assertEqual(run_all.modules(["no-such-module-xyz"]), [])


class ReportTest(unittest.TestCase):
    def render(self, results):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = run_all.report(results, 12.0)
        return code, buf.getvalue()

    def test_all_green_exit_zero_and_lists_slowest_first(self):
        code, text = self.render([result("tests.test_a", 1), result("tests.test_b", 9)])
        self.assertEqual(code, 0)
        self.assertLess(text.index("tests.test_b"), text.index("tests.test_a"))
        self.assertIn("2 个模块 / 6 条测试", text)
        self.assertIn("总耗时 12s", text)
        self.assertIn("CPU 合计 5s", text)

    def test_failure_exit_one_and_shows_tail(self):
        code, text = self.render([result("tests.test_bad", fails=1, out="x\n" * 40 + "AssertionError: nope\n")])
        self.assertEqual(code, 1)
        self.assertIn("AssertionError: nope", text)
        self.assertIn("失败模块：tests.test_bad", text)

    def test_collection_error_counts_as_failure(self):
        code, _ = self.render([result("tests.test_broken", ran=-1, errs=1)])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
