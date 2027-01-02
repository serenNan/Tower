"""tasks.py park / unpark：停放一条线（窗口可关、任务保留）与恢复。"""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from tower_app import tasks
from tower_plugins.hub.ledger import tasks_release
from tower_plugins.hub.ledger import tasks_park
from tests.test_tasks import TasksTestCase

LIVE = {"runtime": "claude", "session": "sess-1", "cwd": "/repo/wt"}


class ParkTests(TasksTestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tasks.main(list(argv))
        return code, out.getvalue()

    def add(self, title="等客户样单", pane="w3J:p1"):
        code, out = self.run_cli("add", "--title", title, "--space", "w3J", "--pane", pane, "--hub", "personal")
        self.assertEqual(code, 0, out)
        return json.loads(out)["id"]

    def task(self, tid):
        with open(self.tasks_file) as f:
            return next(t for t in json.load(f)["tasks"] if t["id"] == tid)

    def park(self, tid, *extra, info=LIVE):
        with patch.object(tasks_park, "pane_agent", return_value=dict(info)):
            return self.run_cli("park", str(tid), "--waiting-on", "客户", "--waiting-for", "回传样单", *extra)

    def test_released_field_corrupt_raises_instead_of_temp_list(self):
        for bad in ("x", {"a": 1}, 0):
            with self.assertRaises(ValueError):
                tasks_release._released({"released": bad})
        data = {}
        self.assertIs(tasks_release._released(data), data["released"])

    def test_park_records_resume_info_and_clears_pane(self):
        tid = self.add()
        code, out = self.park(tid, "--next-step", "拿到样单后重抽", "--remind-days", "3", "--model", "opus")
        self.assertEqual(code, 0, out)
        t = self.task(tid)
        self.assertEqual((t["state"], t["pane"]), ("parked", ""))
        p = t["parked"]
        self.assertEqual((p["waiting_on"], p["waiting_for"], p["next_step"], p["remind_after_days"]),
                         ("客户", "回传样单", "拿到样单后重抽", 3))
        self.assertEqual((p["runtime"], p["session"], p["cwd"], p["old_pane"], p["model"]),
                         ("claude", "sess-1", "/repo/wt", "w3J:p1", "opus"))
        self.assertTrue(p["at"])
        self.assertEqual(t["stages"][-1]["stage"], "停放")

    def test_explicit_session_wins_over_pane(self):
        tid = self.add()
        self.assertEqual(self.park(tid, "--session", "sess-x", "--runtime", "pi")[0], 0)
        p = self.task(tid)["parked"]
        self.assertEqual((p["session"], p["runtime"]), ("sess-x", "pi"))

    def test_refuses_without_session_and_leaves_ledger_untouched(self):
        tid = self.add()
        before = self.task(tid)
        code, out = self.park(tid, info={})
        self.assertEqual(code, 1)
        self.assertIn("会话", out)
        self.assertEqual(self.task(tid), before)

    def test_stale_ledger_session_is_not_trusted(self):
        tid = self.add()
        self.run_cli("set", str(tid), "--session", "stale-sid")
        self.assertEqual(self.park(tid, info={})[0], 1)
        self.assertEqual(self.task(tid)["state"], "running")

    def test_reopen_refuses_parked_line(self):
        tid = self.add()
        self.run_cli("set", str(tid), "--state", "closed")
        self.run_cli("reopen", str(tid), "--pane", "w3J:p1")
        self.assertEqual(self.park(tid)[0], 0)
        self.assertEqual(self.run_cli("reopen", str(tid), "--pane", "w3J:p5")[0], 1)
        self.assertEqual(self.task(tid)["state"], "parked")

    def test_unpark_refuses_empty_or_taken_pane_and_unknown_id(self):
        tid = self.add()
        self.park(tid)
        self.add("占着窗口的线", "w3J:p2")
        for pane in ("", "w3J:p2"):
            self.assertEqual(self.run_cli("unpark", str(tid), "--pane", pane)[0], 1)
        self.assertEqual(self.task(tid)["state"], "parked")
        self.assertEqual(self.run_cli("unpark", "Z", "--pane", "w3J:p7")[0], 1)

    def test_refuses_closed_and_already_parked(self):
        tid = self.add()
        self.assertEqual(self.park(tid)[0], 0)
        self.assertEqual(self.park(tid)[0], 1)
        other = self.add("已关的线", "w3J:p2")
        self.run_cli("set", str(other), "--state", "closed")
        self.assertEqual(self.park(other)[0], 1)

    def test_parked_keeps_its_number(self):
        tid = self.add()
        self.park(tid)
        self.assertNotEqual(self.add("另一条", "w3J:p9"), tid)

    def test_sync_does_not_close_parked(self):
        tid = self.add()
        self.park(tid)
        with open(self.tasks_file) as f:
            data = json.load(f)
        next(t for t in data["tasks"] if t["id"] == tid)["pane"] = "w3J:p1"  # 手改台账留了旧 pane 也不能被关
        with open(self.tasks_file, "w") as f:
            json.dump(data, f)
        with patch.object(tasks, "_live_panes", return_value=set()):
            self.assertEqual(tasks.sync()["closed"], [])
        self.assertEqual(self.task(tid)["state"], "parked")

    def test_unpark_writes_new_pane_and_drops_record(self):
        tid = self.add()
        self.park(tid)
        code, out = self.run_cli("unpark", str(tid), "--pane", "w3J:p7", "--session", "sess-2")
        self.assertEqual(code, 0, out)
        t = self.task(tid)
        self.assertEqual((t["state"], t["pane"], t["session"]), ("running", "w3J:p7", "sess-2"))
        self.assertNotIn("parked", t)
        self.assertEqual(t["stages"][-1]["stage"], "恢复")

    def test_unpark_refuses_line_that_is_not_parked(self):
        tid = self.add()
        code, out = self.run_cli("unpark", str(tid), "--pane", "w3J:p7")
        self.assertEqual(code, 1)
        self.assertEqual(self.task(tid)["pane"], "w3J:p1")


class PaneAgentTests(unittest.TestCase):
    def run_with(self, stdout, code=0, pane="w3J:p1"):
        done = type("P", (), {"returncode": code, "stdout": stdout})()
        self.calls = []
        with patch.object(tasks_park.subprocess, "run", side_effect=lambda cmd, **kw: (
                self.calls.append(list(cmd)) or done)):
            return tasks_park.pane_agent("herdr", pane)

    def test_reads_runtime_session_cwd_and_terminal(self):
        panes = [{"pane_id": "w3J:p0"}, {"pane_id": "w3J:p1", "agent": "pi", "cwd": "/r", "terminal_id": "term_1",
                                         "agent_session": {"kind": "path", "value": "/s/x.jsonl"}}]
        self.assertEqual(self.run_with(json.dumps({"result": {"panes": panes}})),
                         {"runtime": "pi", "session": "/s/x.jsonl", "cwd": "/r", "terminal": "term_1"})
        # 必须显式查这个 pane 所在的工作区：默认列表只覆盖当前工作区，别的 space 查不到
        self.assertEqual(self.calls[-1][1:5], ["pane", "list", "--workspace", "w3J"])

    def test_unknown_pane_or_broken_output_gives_empty(self):
        self.assertEqual(self.run_with(json.dumps({"result": {"panes": []}})), {})
        self.assertEqual(self.run_with("not json"), {})
        self.assertEqual(self.run_with("{}", code=1), {})
        self.assertEqual(self.run_with(json.dumps({"result": {"panes": []}}), pane="no-ws"), {})


if __name__ == "__main__":
    unittest.main()
