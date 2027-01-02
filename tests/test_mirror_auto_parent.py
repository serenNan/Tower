"""自动登记父子归属：会话、台账、登记库和命令调用全 mock，不碰真实窗口和消息库。"""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.messages.auto_parent as ap


def row(pid, tab="t1", agent="pi", sid="sid-x", **over):
    return dict(id=pid, tab_id=tab, agent=agent, sid=sid, identity_pending=False) | over


LEAD = row("p1", agent="codex", sid="lead-sid")
TASKS = {"p1": {"id": "A"}}


class CandidatesTest(unittest.TestCase):
    def test_worker_in_leader_tab_is_attached(self):
        self.assertEqual(ap.candidates([LEAD, row("p2"), row("p3", sid="")], TASKS, {}), [("p2", "lead-sid"), ("p3", "lead-sid")])

    def test_skips_registered_shell_other_tab_and_ledger_panes(self):
        rows = [LEAD, row("p2"), row("p3", agent=""), row("p4", tab="t2"), row("p5", tab="t3"), row("p6", tab="t3")]
        tasks = TASKS | {"p5": {"id": "B"}}
        self.assertEqual(ap.candidates(rows, tasks, {"p2": {"parent_session": "x"}}), [("p6", "sid-x")])

    def test_tab_with_two_ledger_lines_or_unready_leader_is_skipped(self):
        two = [LEAD, row("p2", sid="other"), row("p3")]
        self.assertEqual(ap.candidates(two, TASKS | {"p2": {"id": "B"}}, {}), [])
        for change in (dict(sid=""), dict(identity_pending=True)):
            with self.subTest(change=change):
                self.assertEqual(ap.candidates([LEAD | change, row("p2")], TASKS, {}), [])


class TickTest(unittest.TestCase):
    def setUp(self):
        ap._DONE.clear()
        ap._TRIES.clear()
        ap._RETRY_AFTER.clear()
        self.enterContext(mock.patch.object(ap.sess, "sessions", return_value=[("g", [LEAD, row("p2")])]))
        self.enterContext(mock.patch.object(ap.dix, "by_pane", return_value=TASKS))
        self.enterContext(mock.patch.object(ap.mirror_parent, "database_path", return_value="/db"))
        self.load = self.enterContext(mock.patch.object(ap.mirror_pane_parent, "load", return_value={}))
        self.enterContext(mock.patch.object(ap.mirror_pane_parent, "clear_cache"))
        self.enterContext(mock.patch("builtins.print"))
        self.run_ = self.enterContext(mock.patch.object(ap.subprocess, "run"))

    def test_registers_once_as_leader(self):
        self.run_.return_value = subprocess.CompletedProcess([], 0, "", "")
        ap.tick()
        ap.tick()
        self.assertEqual(self.run_.call_count, 1)
        self.assertEqual(self.run_.call_args.args[0][1:], [str(ap.MSG_PY), "--session", "lead-sid", "set-pane-parent", "p2"])

    def test_failure_retries_then_gives_up(self):
        self.run_.return_value = subprocess.CompletedProcess([], 1, "", "不同页签")
        for _ in range(5):
            ap.tick()
        self.assertEqual(self.run_.call_count, ap.MAX_TRIES)

    def test_unreadable_db_does_nothing(self):
        self.load.return_value = None
        ap.tick()
        self.run_.assert_not_called()

    def test_cooldown_retries_after_window_and_succeeds(self):
        clock = [100.0]
        self.enterContext(mock.patch.object(ap.time, "monotonic", side_effect=lambda: clock[0]))
        self.run_.return_value = subprocess.CompletedProcess([], 1, "", "同一 session 对应多个会话，拒绝歧义路由")
        for _ in range(5):
            ap.tick()
        self.assertEqual(self.run_.call_count, ap.MAX_TRIES)
        self.assertNotIn("p2", ap._DONE)
        clock[0] += ap.RETRY_COOLDOWN + 1
        self.run_.return_value = subprocess.CompletedProcess([], 0, "", "")
        ap.tick()
        ap.tick()
        self.assertEqual(self.run_.call_count, ap.MAX_TRIES + 1)
        self.assertIn("p2", ap._DONE)
        self.assertNotIn("p2", ap._RETRY_AFTER)

    def test_closed_pane_pruned_from_state(self):
        self.run_.return_value = subprocess.CompletedProcess([], 0, "", "")
        ap.tick()
        self.assertIn("p2", ap._DONE)
        with mock.patch.object(ap.sess, "sessions", return_value=[("g", [LEAD])]):
            ap.tick()
        self.assertNotIn("p2", ap._DONE)


if __name__ == "__main__":
    unittest.main()
