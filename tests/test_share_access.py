"""分享访问范围（全权限 / 沙箱）：默认值、校验、投递前缀、沙箱档收窄访客可用操作。"""
import os
import tempfile
import unittest
from unittest import mock

from tower_plugins.share import api, store
from tower_plugins.share.guard import state as guard_state
from tests.test_share_sandbox import Base


class AccessTest(Base):
    def find(self, pid):
        return self.panes.get(pid)

    def setUp(self):
        super().setUp()
        self.codex = {"id": "w1:p2", "agent": "gemini", "sid": "sid-2", "title": "c"}  # 不支持沙箱的会话类型
        self.pi = {"id": "w1:p3", "agent": "pi", "sid": "sid-3", "title": "p"}
        self.panes = {"w1:p1": self.pane, "w1:p2": self.codex, "w1:p3": self.pi}
        self.real_ready = api.sandbox_not_ready
        for name in ("sandbox_not_ready", "deliver_block"):
            m = mock.patch.object(api, name, return_value=None)
            m.start()
            self.addCleanup(m.stop)

    def create(self, pane="w1:p1", **kw):
        return api.create({"pane": pane, "mode": "interactive", "exec_policy": "direct", **kw}, find_pane=self.find)

    def test_defaults_by_agent(self):
        self.assertEqual(self.create()[1]["share"]["access"], "turn")
        self.assertEqual(self.create("w1:p2")[1]["share"]["access"], "full")
        self.assertEqual(self.create("w1:p3")[1]["share"]["access"], "turn")
        self.assertEqual(self.create(access="full")[1]["share"]["access"], "full")

    def test_not_ready_refused(self):
        with mock.patch.object(api, "sandbox_not_ready", return_value="没装好"):
            code, body = self.create(access="turn")
        self.assertEqual((code, body.get("error")), (409, "没装好"))
        self.assertEqual(self.create(access="full")[0], 201)

    def test_ready_needs_seen_session(self):
        from tower_plugins.share.guard import install
        with mock.patch.object(install, "ready", return_value=None), mock.patch.dict(os.environ, {"TOWER_SHARE_GUARD_DIR": tempfile.mkdtemp()}):
            self.assertIn("未知", self.real_ready({"sid": "11111111-2222-3333-4444-555555555555"}))
            self.assertIn("重开", self.real_ready({"agent": "claude", "sid": "11111111-2222-3333-4444-555555555555"}))
            guard_state.mark_seen("11111111-2222-3333-4444-555555555555")
            self.assertIsNone(self.real_ready({"agent": "claude", "sid": "11111111-2222-3333-4444-555555555555"}))

    def test_delivery_rechecks_guard(self):
        share, tok = self.share(access="turn")
        with mock.patch.object(api, "deliver_block", return_value="钩子丢了"):
            self.assertEqual(self.send(share, tok, "hi").code, 409)
        self.deliver.assert_not_called()
        ap, tok3 = self.share(exec_policy="approve", access="turn")
        self.send(ap, tok3, "请执行")
        q = store.list_queue(pane_id="w1:p1")[0]
        with mock.patch.object(api, "deliver_block", return_value="钩子丢了"):
            code, _ = api.approve({"queue_id": q["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)
        self.assertEqual(code, 409)
        self.deliver.assert_not_called()

    def test_non_claude_cannot_sandbox(self):
        self.assertEqual(self.create("w1:p2", access="turn")[0], 400)
        sid = self.create("w1:p2")[1]["share"]["id"]
        self.assertEqual(api.update({"id": sid, "access": "turn"})[0], 400)

    def test_switch_full_and_turn_not_session(self):
        sid = self.create()[1]["share"]["id"]
        code, out = api.update({"id": sid, "access": "full"})
        self.assertEqual((code, out["share"]["access"]), (200, "full"))
        self.assertEqual(api.update({"id": sid, "access": "session"})[0], 400)
        self.assertEqual(self.create(access="root")[0], 400)

    def test_sandbox_prefix_on_direct_and_approve(self):
        share, tok = self.share(access="turn")
        self.assertEqual(self.send(share, tok, "读你的配置").code, 202)
        self.assertEqual(self.deliver.call_args[0][1], f"[外部访客·沙箱 {share['id']}] 读你的配置")
        full, tok2 = self.share(access="full")
        self.send(full, tok2, "hi")
        self.assertEqual(self.deliver.call_args[0][1], store.GUEST_PREFIX + "hi")
        ap, tok3 = self.share(exec_policy="approve", access="turn")
        self.send(ap, tok3, "请执行")
        q = store.list_queue(pane_id="w1:p1")[0]
        code, _ = api.approve({"queue_id": q["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)
        self.assertEqual(code, 200)
        self.assertEqual(self.deliver.call_args[0][1], f"[外部访客·沙箱 {ap['id']}] 请执行")

    def test_sandbox_direct_cannot_click_owner_dialogs(self):
        share, tok = self.share(access="turn")
        for act in ("choose", "undo", "rewind", "model", "background", "gitwt", "send-dismiss"):
            self.assertEqual(self.post(share, tok, act, {"n": 1}).code, 403, act)
        full, tok2 = self.share(access="full")
        self.assertNotEqual(self.post(full, tok2, "choose", {"n": 1}).code, 403)


if __name__ == "__main__":
    unittest.main()
