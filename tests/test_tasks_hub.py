"""tasks add/set --hub 使用临时台账，禁止访问真实台账和 herdr。"""
import contextlib
import io
import unittest

from tower_app import tasks
from tests.test_tasks import TasksTestCase


class TestTaskHub(TasksTestCase):
    def command(self, *argv):
        args = tasks.build_parser().parse_args(argv)
        return args.func(args)

    def test_add_and_set_persist_explicit_hub(self):
        task = self.command("add", "--title", "个人任务", "--hub", "personal")
        self.assertEqual(task["hub"], "personal")
        self.assertEqual(self.command("get", str(task["id"]))["hub"], "personal")
        with self.assertRaises(ValueError):
            self.command("set", str(task["id"]), "--hub", "work")
        self.assertEqual(self.command("get", str(task["id"]))["hub"], "personal")

    def test_omitted_hub_preserves_existing_value_and_legacy_fallback(self):
        task = self.command("add", "--title", "旧任务", "--space", "w3J")
        self.assertNotIn(task.get("hub"), ("work", "personal"))
        self.command("set", str(task["id"]), "--hub", "personal")
        self.command("set", str(task["id"]), "--title", "新标题")
        self.assertEqual(self.command("get", str(task["id"]))["hub"], "personal")

    def test_parser_rejects_invalid_hub_for_add_and_set(self):
        for argv in (("add", "--title", "任务"), ("set", "1")):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    tasks.build_parser().parse_args([*argv, "--hub", "other"])
