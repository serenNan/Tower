"""两域编号契约；真实台账、herdr 和 Telegram 均不访问。"""
import unittest
from tower_plugins.hub.ledger import task_ids
from tower_app import tasks
from tests.test_tasks import TasksTestCase


class TestTaskIdContract(unittest.TestCase):
    def test_normalization_and_excel_order(self):
        self.assertEqual(task_ids.parse_id("g"), "G")
        self.assertEqual(task_ids.parse_id("7"), 7)
        self.assertEqual(task_ids.letter_id(26), "Z")
        self.assertEqual(task_ids.letter_id(27), "AA")
        self.assertLess(task_ids.id_order("Z"), task_ids.id_order("AA"))
        for value in ("", "0", "-1", "1A", "#G"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                task_ids.parse_id(value)

    def test_legacy_hub_and_lookup_isolation(self):
        legacy = {"id": 7, "space": "w3J", "state": "closed"}
        work = {"id": 7, "hub": "work", "state": "running"}
        personal = {"id": "G", "hub": "personal", "state": "running"}
        self.assertEqual(task_ids.effective_hub(legacy), "personal")
        self.assertFalse(task_ids.matches(legacy, 7))
        data = {"tasks": [legacy, work, personal]}
        self.assertIs(tasks._find(data, 7), work)
        self.assertIs(tasks._find(data, "g"), personal)


class TestSplitTaskIds(TasksTestCase):
    def command(self, *argv):
        return tasks.build_parser().parse_args(argv).func(
            tasks.build_parser().parse_args(argv))

    def test_independent_pools_reuse_and_mixed_list(self):
        p = self.command("add", "--title", "个人", "--hub", "personal")
        w = self.command("add", "--title", "工作")
        self.assertEqual((p["id"], w["id"]), ("A", 1))
        self.assertEqual(self.command("add", "--title", "个人二", "--hub", "personal")["id"], "B")
        self.command("close", "a")
        self.assertEqual(self.command("add", "--title", "个人三", "--hub", "personal")["id"], "A")
        self.assertEqual(len(self.command("list")), 4)
        self.assertEqual(self.command("get", "1")["title"], "工作")

    def test_space_fallback_and_cross_domain_set_rejected(self):
        p = self.command("add", "--title", "个人", "--space", "w3J")
        self.assertEqual(p["id"], "A")
        with self.assertRaises(ValueError):
            self.command("set", "A", "--hub", "work")
        self.assertEqual(self.command("get", "A")["title"], "个人")

    def test_renumber_type_and_duplicate_guards(self):
        self.command("add", "--title", "甲", "--hub", "personal")
        self.command("add", "--title", "乙", "--hub", "personal")
        with self.assertRaises(ValueError):
            self.command("renumber", "A", "1")
        with self.assertRaises(ValueError):
            self.command("renumber", "A", "B")
        self.assertEqual(self.command("renumber", "A", "AA")["id"], "AA")
