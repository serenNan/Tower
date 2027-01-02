"""stages 单测 + tasks.py set --stage/--flow 走 CLI 的集成测试（临时台账）。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tower_plugins.hub.ledger import stages
from tower_app import tasks


class TestApply(unittest.TestCase):
    def test_records_history_only_on_change(self):
        t = {}
        stages.apply(t, "T1", "排查")
        stages.apply(t, "T2", "排查")
        stages.apply(t, "T3", "方案")
        self.assertEqual(t["stage"], "方案")
        self.assertEqual(t["flow"], "改码")
        self.assertEqual(t["stages"], [{"stage": "排查", "at": "T1"}, {"stage": "方案", "at": "T3"}])

    def test_readonly_stage_infers_flow(self):
        t = {}
        stages.apply(t, "T", "调研")
        self.assertEqual(t["flow"], "只读")

    def test_stage_not_in_flow_rejected(self):
        t = {"flow": "只读"}
        with self.assertRaises(ValueError):
            stages.apply(t, "T", "实现")
        with self.assertRaises(ValueError):
            stages.apply({}, "T", "瞎写")
        with self.assertRaises(ValueError):
            stages.apply({}, "T", flow="随便")

    def test_readonly_can_wait_for_user(self):
        t = {"flow": "只读"}
        stages.apply(t, "T", "等批")  # 只读线等你拍板也亮红灯
        self.assertEqual(t["stage"], "等批")

    def test_flow_switch_then_stage(self):
        t = {"flow": "只读", "stage": "调研"}
        stages.apply(t, "T", "实现", "改码")
        self.assertEqual((t["flow"], t["stage"]), ("改码", "实现"))

    def test_flow_of_guess(self):
        self.assertEqual(stages.flow_of({}), "改码")
        self.assertEqual(stages.flow_of({"stage": "等回复"}), "只读")


class TestCli(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.f = os.path.join(d.name, "tasks.json")
        env = {"TOWER_TASKS_FILE": self.f, "TOWER_PIN_CMD": "", "TOWER_PIN_LOG": os.path.join(d.name, "p.log"),
               "TOWER_PIN_LOCK": os.path.join(d.name, "p.lock")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("TOWER_TG_CHAT", None)
        self.run_cli("add", "--title", "活")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = tasks.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def task(self):
        return json.load(open(self.f, encoding="utf-8"))["tasks"][0]

    def test_set_stage_and_close(self):
        self.assertEqual(self.run_cli("set", "1", "--stage", "方案")[0], 0)
        self.assertEqual(self.task()["stage"], "方案")
        self.run_cli("close", "1")
        t = self.task()
        self.assertEqual((t["state"], t["stage"]), ("closed", "关闭"))
        self.assertEqual([s["stage"] for s in t["stages"]], ["方案", "关闭"])

    def test_bad_stage_exit_1_and_file_untouched(self):
        before = open(self.f, encoding="utf-8").read()
        rc, _, err = self.run_cli("set", "1", "--flow", "只读", "--stage", "部署")
        self.assertEqual(rc, 1)
        self.assertIn("部署", err)
        self.assertEqual(open(self.f, encoding="utf-8").read(), before)

    def test_set_without_stage_unchanged(self):
        self.run_cli("set", "1", "--awaiting", "x")
        self.assertNotIn("stage", self.task())


if __name__ == "__main__":
    unittest.main()
