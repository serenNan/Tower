"""发现快照里同一 session_id 对应多个 pane：只把这个 session 剔除（写日志），其余会话照常；调用者或收件人是它才报错。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages import Transport

DUP = "00000000-0000-4000-8000-000000000401"


def row(sid, name, pane, runtime="codex"):
    return {"session_id": sid, "name": name, "runtime": runtime, "pane": pane, "status": "idle"}


class TestDuplicateSession(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(tmp) / "messages.sqlite3")
        self.transport = Transport()
        self.transport.rows[1].update(terminal_id="t-cx", workspace_id="w", tab_id="t")  # pane 登记要生命周期锚点
        self.transport.rows[0].update(terminal_id="t-oc", workspace_id="w", tab_id="t")
        self.transport.rows += [row(DUP, "戊方", "w2M:pPD"), row(DUP, "clientgg-issues", "w2M:pPW")]
        self.oc = MessageService("oc", self.store, self.transport)

    def svc(self, sid):
        return MessageService(sid, self.store, self.transport)

    def test_others_work_and_dup_is_not_listed(self):
        names = {a["session_id"] for a in self.oc.list_agents()}
        self.assertIn("cx", names)
        self.assertNotIn(DUP, names)
        sent = self.oc.send_message("cx", "hi", "k1")
        self.assertEqual(sent["recipient"], "cx")
        self.assertEqual(self.oc.set_pane_parent("p2")["parent_session"], "oc")  # pane 关系也不受影响

    def test_dropping_dup_logs_one_line_with_sid_and_panes(self):
        with self.assertLogs("tower_plugins.messages.service", "WARNING") as cm:
            self.oc.list_agents()
        text = "\n".join(cm.output)
        self.assertIn(DUP, text)
        self.assertIn("w2M:pPD", text)
        self.assertIn("w2M:pPW", text)

    def test_target_is_dup_reports_ambiguity(self):
        for to in (DUP, "戊方", "clientgg-issues"):
            with self.subTest(to=to), self.assertRaisesRegex(ValueError, "同一 session"):
                self.oc.send_message(to, "hi", "k-" + to)

    def test_caller_is_dup_reports_ambiguity(self):
        with self.assertRaisesRegex(ValueError, "同一 session"):
            self.svc(DUP).list_agents()
        with self.assertRaisesRegex(ValueError, "同一 session"):
            self.svc(DUP).send_message("cx", "hi", "k2")

    def test_no_dup_means_no_log_and_no_change(self):
        self.transport.rows = [r for r in self.transport.rows if r["session_id"] != DUP]
        with self.assertNoLogs("tower_plugins.messages.service", "WARNING"):
            self.assertTrue(self.oc.list_agents())

    def test_dup_resolved_when_one_pane_goes_away(self):
        self.transport.rows = [r for r in self.transport.rows if r["pane"] != "w2M:pPW"]
        self.assertIn(DUP, {a["session_id"] for a in self.oc.list_agents()})


if __name__ == "__main__":
    unittest.main()
