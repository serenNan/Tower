"""tasks 的 --cat：取值限定，工作线开线必填 cat 和 company；临时台账，不碰真实台账。"""
import contextlib
import io
import json
import os
import unittest

from tower_app import tasks
from tests.test_tasks import TasksTestCase


class TestTaskCat(TasksTestCase):
    def run_main(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            return tasks.main(list(argv)), err.getvalue()

    def load(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return json.load(f)

    def test_work_add_with_cat_and_company_persists(self):
        code, _ = self.run_main("add", "--hub", "work", "--cat", "fix", "--company", "乙方", "--title", "乙方 · 1 x")
        self.assertEqual(code, 0)
        self.assertEqual(self.load()["tasks"][0]["cat"], "fix")

    def test_work_add_without_cat_or_company_fails_with_hint(self):
        for argv in (("--company", "乙方"), ("--cat", "fix"), ()):
            with self.subTest(argv=argv):
                code, err = self.run_main("add", "--hub", "work", "--title", "t", *argv)
                self.assertEqual(code, 1)
                self.assertIn("--cat", err)
                self.assertIn("--company", err)
        self.assertFalse(os.path.exists(self.tasks_file))

    def test_personal_and_unset_hub_not_affected(self):
        self.assertEqual(self.run_main("add", "--hub", "personal", "--title", "p")[0], 0)
        self.assertEqual(self.run_main("add", "--title", "q")[0], 0)

    def test_cat_rejects_unknown_value_and_set_accepts_valid(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            tasks.build_parser().parse_args(["add", "--title", "t", "--cat", "bogus"])
        self.run_main("add", "--title", "q")
        self.assertEqual(self.run_main("set", "1", "--cat", "general", "--company", "通用")[0], 0)
        self.assertEqual(self.load()["tasks"][0]["cat"], "general")


if __name__ == "__main__":
    unittest.main()
