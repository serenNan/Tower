"""停放准备：保号中态复用 state=parked，让 sync 豁免，但不改 free_id 判据。"""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from tower_app import tasks
from tower_plugins.hub.ledger import task_ids, tasks_park
from tests.test_tasks import TasksTestCase

LIVE = {"runtime": "claude", "session": "sess-1", "cwd": "/repo/wt", "terminal": "term-1"}
PARK_ID = "11111111-2222-3333-4444-555555555555"
GEN = "gen000000001"


class ParkPrepareTest(TasksTestCase):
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

    def add_with_session(self, session, title="货代规则修复", pane="w3J:p1"):
        code, out = self.run_cli("add", "--title", title, "--space", "w3J", "--pane", pane,
                                 "--hub", "work", "--cat", "fix", "--company", "乙方",
                                 "--session", session)
        self.assertEqual(code, 0, out)
        return json.loads(out)["id"]

    def patch_task(self, tid, patch):
        data = self.ledger()
        for t in data["tasks"]:
            if t["id"] == tid:
                t.update(patch)
        with open(self.tasks_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    def raw(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return f.read()

    def ledger(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return json.load(f)

    def prepare(self, tid, *extra, pane="w3J:p1"):
        return self.run_cli("park-prepare", str(tid), "--park-id", PARK_ID, "--generation", GEN,
                            "--expect-pane", pane, *extra)

    def test_prepare_marks_parked_with_generation_and_anchor(self):
        tid = self.add()
        code, out = self.prepare(tid, "--expect-terminal", "term-1", "--expect-session", "sess-1")
        self.assertEqual(code, 0, out)
        t = next(t for t in self.ledger()["tasks"] if t["id"] == tid)
        self.assertEqual((t["state"], t["pane"]), ("parked", ""))
        self.assertEqual(t["parked"]["park_id"], PARK_ID)
        self.assertEqual(t["parked"]["generation"], GEN)
        self.assertEqual(t["parked"]["anchor"],
                         {"pane": "w3J:p1", "terminal": "term-1", "session": "sess-1"})

    def test_prepare_keeps_number_occupied(self):
        """保号：prepare 之后这个号仍然被占，不能被再分配出去。"""
        tid = self.add()
        self.assertEqual(self.prepare(tid)[0], 0)
        data = self.ledger()
        self.assertIn(tid, {t["id"] for t in data["tasks"] if t.get("state") != "closed"})
        self.assertNotEqual(task_ids.free_id(data, "work"), tid)

    def test_prepare_blocks_reassignment_of_the_same_number(self):
        """同一编号在 prepare 后不会被新任务拿走（号仍占），只有 release 后才空出。"""
        tid = self.add()
        self.assertEqual(self.prepare(tid)[0], 0)
        code, out = self.run_cli("add", "--title", "抢号", "--space", "w3J", "--pane", "w3J:p2",
                                 "--hub", "work", "--cat", "fix", "--company", "乙方")
        self.assertEqual(code, 0, out)
        self.assertNotEqual(json.loads(out)["id"], tid)

    def test_sync_does_not_close_parked_task_whose_pane_is_gone(self):
        tid = self.add()
        self.assertEqual(self.prepare(tid)[0], 0)
        with patch.object(tasks, "_live_panes", return_value={"other:pane"}):
            out = tasks.sync()
        self.assertEqual(out["closed"], [])
        t = next(t for t in self.ledger()["tasks"] if t["id"] == tid)
        self.assertEqual(t["state"], "parked")

    def test_stale_pane_refuses_and_leaves_ledger_bytes_untouched(self):
        tid = self.add()
        before = self.raw()
        code, out = self.prepare(tid, pane="w3J:zzz")
        self.assertEqual(code, 1)
        self.assertIn("窗口", out)
        self.assertEqual(self.raw(), before)

    def test_wrong_generation_refuses(self):
        tid = self.add()
        self.assertEqual(self.prepare(tid)[0], 0)
        code, out = self.run_cli("park-prepare", str(tid), "--park-id", PARK_ID,
                                 "--generation", "gen999999999", "--expect-pane", "w3J:p1")
        self.assertEqual(code, 1)
        self.assertIn("代次", out)

    def test_prepare_retry_with_different_anchor_refuses(self):
        """同一 park_id + 代次，但原窗口锚点不一致：不是同一次停放，拒绝且不动字节。"""
        tid = self.add()
        self.assertEqual(self.prepare(tid, "--expect-terminal", "term-1")[0], 0)
        before = self.raw()
        code, out = self.prepare(tid, "--expect-terminal", "term-9")
        self.assertEqual(code, 1)
        self.assertIn("锚点", out)
        self.assertEqual(self.raw(), before)

    def test_prepare_records_source_identity_for_later_release_cas(self):
        tid = self.add()
        self.assertEqual(self.prepare(tid)[0], 0)
        t = next(t for t in self.ledger()["tasks"] if t["id"] == tid)
        src = t["parked"]["source"]
        self.assertEqual({k: src[k] for k in ("id", "title", "hub", "space", "company", "cat")},
                         {"id": tid, "title": "货代规则修复", "hub": "work", "space": "w3J",
                          "company": "乙方", "cat": "fix"})
        self.assertEqual(src["created"], t["created"])

    def test_prepare_twice_is_idempotent(self):
        tid = self.add()
        self.assertEqual(self.prepare(tid)[0], 0)
        self.assertEqual(self.prepare(tid)[0], 0)
        t = next(t for t in self.ledger()["tasks"] if t["id"] == tid)
        self.assertEqual(t["parked"]["park_id"], PARK_ID)

    def test_prepare_syncs_stale_ledger_session_to_the_live_one(self):
        """台账 session 停在旧会话（窗口里已经是新会话）：同一次写入里跟着改，别让释放卡在 session 上。"""
        tid = self.add_with_session("sess-old")
        code, out = self.prepare(tid, "--expect-terminal", "term-1", "--expect-session", "sess-new")
        self.assertEqual(code, 0, out)
        t = next(t for t in self.ledger()["tasks"] if t["id"] == tid)
        self.assertEqual(t["session"], "sess-new")
        self.assertEqual(t["parked"]["anchor"]["session"], "sess-new")

    def test_prepare_leaves_ledger_session_alone_without_a_live_value(self):
        tid = self.add_with_session("sess-old")
        self.assertEqual(self.prepare(tid)[0], 0)
        t = next(t for t in self.ledger()["tasks"] if t["id"] == tid)
        self.assertEqual(t["session"], "sess-old", "没给实时会话就不动台账")

    def test_prepare_refuses_to_sync_session_when_terminal_was_not_verified(self):
        """台账记着终端却没带 --expect-terminal：终端没核过就不许跟 session，免得掩盖换了窗口。"""
        tid = self.add_with_session("sess-old")
        self.patch_task(tid, {"terminal": "term-old"})
        before = self.raw()
        code, out = self.prepare(tid, "--expect-session", "sess-new")
        self.assertEqual(code, 1)
        self.assertIn("终端", out)
        self.assertEqual(self.raw(), before)

    def test_prepare_refuses_when_terminal_differs(self):
        """终端对不上说明换了窗口：照样拒，不跟着改台账。"""
        tid = self.add()
        self.patch_task(tid, {"terminal": "term-old"})
        before = self.raw()
        code, out = self.prepare(tid, "--expect-terminal", "term-new")
        self.assertEqual(code, 1)
        self.assertIn("终端", out)
        self.assertEqual(self.raw(), before)

    def test_unknown_task_is_rejected(self):
        code, out = self.prepare(999)
        self.assertEqual(code, 1)
        self.assertIn("不存在", out)

    def test_closed_task_cannot_be_prepared(self):
        tid = self.add()
        self.assertEqual(self.run_cli("close", str(tid))[0], 0)
        code, out = self.prepare(tid)
        self.assertEqual(code, 1)
        self.assertIn("closed", out)


if __name__ == "__main__":
    unittest.main()
