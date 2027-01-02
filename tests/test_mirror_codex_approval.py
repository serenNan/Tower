"""审批卡片准确呈现授权范围，不把网络许可描述为文件修改。"""
import unittest

from tests.test_mirror_codex_input import SID, TURN
import tower_plugins.ai_codex.approval as approval


class ApprovalTests(unittest.TestCase):
    def event(self, method, **extra):
        return dict(id=3, method=method, params=dict(threadId=SID, turnId=TURN, itemId="item", **extra))

    def test_network_approval_shows_host_protocol_even_without_command_or_reason(self):
        event = self.event("item/commandExecution/requestApproval", networkApprovalContext=dict(host="example.com", protocol="tcp"),
                           availableDecisions=["decline", "accept"])
        pending = approval.prepare(event, SID, TURN)
        card = pending["card"]
        self.assertIn("网络", card["q"])
        self.assertIn("example.com", card["q"])
        self.assertIn("tcp", card["q"])
        self.assertNotIn("文件修改", card["q"])
        self.assertEqual([o["t"] for o in card["opts"]], ["拒绝", "允许一次"])
        self.assertEqual(approval.answer(pending, {"approval_token": pending["token"], "n": 1}), {"decision": "decline"})

    def test_file_approval_shows_requested_root(self):
        pending = approval.prepare(self.event("item/fileChange/requestApproval", grantRoot="/tmp/project", reason="写入工作文件"), SID, TURN)
        card = pending["card"]
        self.assertIn("/tmp/project", card["q"])
        self.assertIn("写入工作文件", card["q"])
        self.assertEqual(approval.answer(pending, {"approval_token": pending["token"], "n": 2}), {"decision": "decline"})

    def test_unknown_decisions_do_not_become_allow_buttons(self):
        with self.assertRaises(ValueError):
            approval.prepare(self.event("item/commandExecution/requestApproval", availableDecisions=[{"unknown": "grant"}]), SID, TURN)
