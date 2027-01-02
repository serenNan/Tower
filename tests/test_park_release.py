"""停放释放：窗口没确认关闭就不许释放编号；释放后编号立刻可复用，released[] 只留必要来源。"""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from tower_app import tasks
from tower_plugins.hub.ledger import task_ids, tasks_park
from tests.test_tasks import TasksTestCase

PARK_ID = "11111111-2222-3333-4444-555555555555"
GEN = "gen000000001"


class ParkReleaseTest(TasksTestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tasks.main(list(argv))
        return code, out.getvalue()

    def add(self, title="货代规则修复", pane="w3J:p1"):
        code, out = self.run_cli("add", "--title", title, "--space", "w3J", "--pane", pane,
                                 "--hub", "work", "--cat", "fix", "--company", "乙方")
        self.assertEqual(code, 0, out)
        return json.loads(out)["id"]

    def ledger(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return json.load(f)

    def raw(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return f.read()

    def prepared(self, tid, pane="w3J:p1", session="sess-1", terminal="term-1"):
        code, out = self.run_cli("park-prepare", str(tid), "--park-id", PARK_ID, "--generation", GEN,
                                 "--expect-pane", pane, "--expect-session", session,
                                 "--expect-terminal", terminal)
        self.assertEqual(code, 0, out)

    def release(self, tid, *extra, gone=True):
        with patch.object(tasks_park, "pane_gone", return_value=(gone, "" if gone else "窗口 w3J:p1 仍在 herdr 里")):
            return self.run_cli("park-release", str(tid), "--park-id", PARK_ID, "--generation", GEN,
                                "--handover", "/repo/.local/parking/" + PARK_ID + "/handover.md", *extra)

    def test_refuses_when_pane_still_alive(self):
        tid = self.add()
        self.prepared(tid)
        before = self.raw()
        code, out = self.release(tid, gone=False)
        self.assertEqual(code, 1)
        self.assertIn("仍在", out)
        self.assertEqual(self.raw(), before)
        self.assertNotIn("released", self.ledger())

    def test_release_moves_task_and_frees_number(self):
        tid = self.add()
        self.prepared(tid)
        code, out = self.release(tid)
        self.assertEqual(code, 0, out)
        data = self.ledger()
        self.assertNotIn(tid, {t["id"] for t in data["tasks"]})
        rec = data["released"][0]
        self.assertEqual((rec["task_id"], rec["park_id"], rec["generation"]), (tid, PARK_ID, GEN))
        self.assertEqual(rec["handover"], "/repo/.local/parking/" + PARK_ID + "/handover.md")
        self.assertTrue({"task_id", "park_id", "generation", "handover"} <= set(rec))
        self.assertEqual(task_ids.free_id(data, "work"), tid)

    def test_release_keeps_short_fields_not_full_history(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        rec = self.ledger()["released"][0]
        self.assertEqual((rec["title"], rec["hub"], rec["company"], rec["cat"]),
                         ("货代规则修复", "work", "乙方", "fix"))

    def test_release_twice_is_idempotent(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        first = self.raw()
        self.assertEqual(self.release(tid)[0], 0)
        self.assertEqual(self.raw(), first)
        self.assertEqual(len(self.ledger()["released"]), 1)

    def test_release_goes_through_when_ledger_session_was_stale(self):
        """台账 session 停在旧会话、prepare 时已跟着实时值更新：释放不再被 session 锚点挡住。"""
        code, out = self.run_cli("add", "--title", "货代规则修复", "--space", "w3J", "--pane", "w3J:p1",
                                 "--hub", "work", "--cat", "fix", "--company", "乙方",
                                 "--session", "sess-old")
        self.assertEqual(code, 0, out)
        tid = json.loads(out)["id"]
        self.prepared(tid, session="sess-new")
        code, out = self.release(tid)
        self.assertEqual(code, 0, out)
        self.assertEqual(task_ids.free_id(self.ledger(), "work"), tid)

    def test_release_refuses_when_task_identity_changed_after_prepare(self):
        """锁内重核任务身份：prepare 之后任务被改（标题/归属），源锚点就不再可信。"""
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.run_cli("set", str(tid), "--title", "被改名了")[0], 0)
        before = self.raw()
        code, out = self.release(tid)
        self.assertEqual(code, 1)
        self.assertIn("身份", out)
        self.assertEqual(self.raw(), before)

    def test_release_refuses_when_positional_id_is_another_task(self):
        tid = self.add()
        self.prepared(tid)
        other = self.add(title="别的线", pane="w3J:p2")
        before = self.raw()
        code, out = self.release(other)
        self.assertEqual(code, 1)
        self.assertIn("停放", out)
        self.assertEqual(self.raw(), before)

    def test_release_refuses_when_anchor_lost_pane(self):
        """必要锚点缺失（老记录没有原窗口号）一律拒，不猜一个窗口去核。"""
        tid = self.add()
        code, out = self.run_cli("park-prepare", str(tid), "--park-id", PARK_ID,
                                 "--generation", GEN, "--expect-pane", "w3J:p1")
        self.assertEqual(code, 0, out)
        data = self.ledger()
        for t in data["tasks"]:
            if t["id"] == tid:
                t["parked"]["anchor"] = {}
        with open(self.tasks_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        before = self.raw()
        code, out = self.release(tid)
        self.assertEqual(code, 1)
        self.assertIn("窗口", out)
        self.assertEqual(self.raw(), before)

    def test_release_retry_with_other_generation_refuses(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        first = self.raw()
        with patch.object(tasks_park, "pane_gone", return_value=(True, "")):
            code, out = self.run_cli("park-release", str(tid), "--park-id", PARK_ID,
                                     "--generation", "gen999999999", "--handover", "/x/handover.md")
        self.assertEqual(code, 1)
        self.assertIn("代次", out)
        self.assertEqual(self.raw(), first)

    def test_release_retry_with_other_handover_refuses(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        first = self.raw()
        with patch.object(tasks_park, "pane_gone", return_value=(True, "")):
            code, out = self.run_cli("park-release", str(tid), "--park-id", PARK_ID,
                                     "--generation", GEN, "--handover", "/tmp/别的文档.md")
        self.assertEqual(code, 1)
        self.assertIn("文档", out)
        self.assertEqual(self.raw(), first)

    def test_stale_generation_refuses(self):
        tid = self.add()
        self.prepared(tid)
        before = self.raw()
        with patch.object(tasks_park, "pane_gone", return_value=(True, "")):
            code, out = self.run_cli("park-release", str(tid), "--park-id", PARK_ID,
                                     "--generation", "gen999999999", "--handover", "/x/handover.md")
        self.assertEqual(code, 1)
        self.assertIn("代次", out)
        self.assertEqual(self.raw(), before)

    def test_wrong_park_id_refuses(self):
        tid = self.add()
        self.prepared(tid)
        before = self.raw()
        with patch.object(tasks_park, "pane_gone", return_value=(True, "")):
            code, out = self.run_cli("park-release", str(tid), "--park-id",
                                     "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                                     "--generation", GEN, "--handover", "/x/handover.md")
        self.assertEqual(code, 1)
        self.assertIn("停放", out)
        self.assertEqual(self.raw(), before)

    def test_task_must_be_parked_before_release(self):
        tid = self.add()
        code, out = self.release(tid)
        self.assertEqual(code, 1)
        self.assertIn("保号", out)
        self.assertEqual(self.ledger()["tasks"][0]["state"], "running")

    def test_released_number_can_be_assigned_to_new_task(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        new = self.add(title="新线")
        self.assertEqual(new, tid)

    def test_new_task_with_reused_number_is_untouched_by_later_release_retry(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        self.assertEqual(self.add(title="新线", pane="w3J:p2"), tid)
        before = {t["id"]: t for t in self.ledger()["tasks"]}[tid]
        self.assertEqual(self.release(tid)[0], 0)
        after = {t["id"]: t for t in self.ledger()["tasks"]}[tid]
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
