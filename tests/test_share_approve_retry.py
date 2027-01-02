"""访客消息审批后投递失败再同意：确定没送到的能重新送；结果不明或文字还留在终端里的绝不自动重发。"""
import unittest
from unittest import mock

from tests.test_share_sandbox import Base  # 先导入：它把脚本目录加进 sys.path
import tower_app.features.web.chat.mirror_send_receipts as receipts
from tower_app.features.web.chat import mirror_send
from tower_plugins.share import api, store


class ApproveRetryTest(Base):
    def setUp(self):
        super().setUp()
        receipts.clear()
        self.addCleanup(receipts.clear)
        self.term = mock.Mock()  # 真回执层 + 假终端
        self.term.transcript_path.return_value = None
        share, _ = self.share(exec_policy="approve", access="full")
        self.share_id = share["id"]
        self.qid = store.enqueue_message(share["id"], "请执行")["id"]

    def approve(self):
        def deliver(pane, text, rid, expected):
            return receipts.dispatch(self.term, pane, text, rid, receipts.identity(pane))
        return api.approve({"queue_id": self.qid, "action": "approve"}, deliver=deliver, find_pane=lambda pid: self.pane)

    def test_rejected_delivery_can_be_approved_again(self):
        """回放：首次同意时会话在等确认，之后再点多少次都是「重复请求」。"""
        self.term.send.side_effect = [(409, "会话在等确认，请先处理确认框再发送"), (202, "ok")]
        code, body = self.approve()
        self.assertEqual((code, store.get_queue(self.qid)["status"]), (409, "pending"))
        self.assertIn("会话在等确认", body["error"])
        self.assertEqual(self.approve()[0], 200)
        self.assertEqual((self.term.send.call_count, store.get_queue(self.qid)["status"]), (2, "approved"))
        self.assertEqual(self.approve()[0], 409)  # 已处理：不会再投第三次
        self.assertEqual(self.term.send.call_count, 2)

    def test_two_approvals_at_once_cannot_resend_with_old_id(self):
        """两处几乎同时点同意：甲投完结果不明并锁住，乙手里还是甲投之前读到的旧记录，不能再投。"""
        self.term.send.return_value = (504, "herdr 提交超时，可能已发送")
        stale = store.get_queue(self.qid)
        self.approve()
        for result in ((504, "x"), (409, "会话在等确认")):  # 锁住、换新号两种放回都一样
            with self.subTest(result=result), mock.patch.object(store, "get_queue", return_value=stale):
                receipts.clear()
                self.assertEqual(self.approve()[0], 409)
        self.assertEqual(self.term.send.call_count, 1)
        self.assertEqual(store.get_queue(self.qid)["send_id"], "")

    def test_unsure_delivery_is_locked_for_good(self):
        """结果不明、或原文还留在终端里：点几次、看板重启（内存回执清空）都不再投，只能拒绝。"""
        for result in ((504, "herdr 提交超时，可能已发送"), (502, "herdr 没响应"),
                       (409, mirror_send.LEFT_MULTILINE), (409, mirror_send.LEFT_IN_BOX)):
            with self.subTest(result=result):
                self.qid = store.enqueue_message(self.share_id, "请执行")["id"]
                self.term.send.reset_mock()
                self.term.send.return_value = result
                self.assertIn(result[1] if result[0] == 409 else "投递失败", self.approve()[1]["error"])
                for _ in range(3):
                    receipts.clear()
                    code, body = self.approve()
                    self.assertEqual(code, 409)
                    self.assertIn("不能重发", body["error"])
                self.assertEqual(self.term.send.call_count, 1)
                self.assertEqual(api.approve({"queue_id": self.qid, "action": "reject"}, deliver=None, find_pane=None)[0], 200)


if __name__ == "__main__":
    unittest.main()
