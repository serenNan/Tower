"""HTTP 审批必须回到创建轮次的同一假 WS，内存更新唤醒现有 token。"""
import http.client
import json
from unittest import mock
import tower_app.features.web.chat.mirror_panel as _docs_panel

from tests.test_mirror_server import Base, KEY, srv
from tests.test_mirror_codex_input import PANE
from tests.test_mirror_codex_owned import ApprovalDaemon, wait_for
import tower_plugins.ai_codex.owned as owned

URL = "/s/" + PANE["id"].replace(":", "%3A")


class OwnedHttpTests(Base):
    def setUp(self):
        super().setUp()
        owned.shutdown()
        self.pane = dict(PANE, name="Owned Codex", status="空闲", color="#8b8d98")
        self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [self.pane])]))
        self.enterContext(mock.patch.object(srv.sess, "_msgs", return_value=(None, [], None)))
        self.enterContext(mock.patch.object(srv.sess, "_enrich"))
        self.enterContext(mock.patch.object(srv.sess.mc, "warm"))
        self.enterContext(mock.patch.object(_docs_panel, "render", return_value=("", False, False, "")))

    def post(self, action, body):
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request("POST", URL + "/" + action, json.dumps(body),
                     {"Origin": "http://" + self.host, "X-Board-Token": srv.csrf(KEY)})
        response = conn.getresponse()
        result = response.status, response.read().decode()
        conn.close()
        return result

    def test_owned_approval_roundtrip_and_memory_change_without_rollout(self):
        daemon = self.enterContext(ApprovalDaemon())
        self.addCleanup(owned.shutdown)
        self.enterContext(mock.patch.object(srv.wait.time, "time", return_value=1000))
        before = srv.wait.token(self.pane)
        self.assertEqual(self.post("send", {"text": "触发假审批"})[0], 202)
        card = wait_for(lambda: owned.snapshot(self.pane))
        self.assertNotEqual(srv.wait.token(self.pane), before)
        code, body, _ = self.req("GET", URL + "/m")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["appr"]["approval_token"], card["approval_token"])
        token = card["approval_token"]
        self.assertEqual(self.post("choose", {"n": 1})[0], 403)
        self.assertEqual(self.post("choose", {"n": True, "approval_token": token})[0], 400)
        self.assertEqual(self.post("choose", {"n": 1, "approval_token": token})[0], 202)
        self.assertEqual(self.post("choose", {"n": 1, "approval_token": token})[0], 409)
        self.assertTrue(daemon.responded.wait(1))
        self.assertEqual(len(daemon.responses), 1)
        wait_for(lambda: PANE["id"] not in owned._OWNED)
        self.assertIsNone(json.loads(self.req("GET", URL + "/m")[1])["appr"])

    def test_original_app_pending_is_explicit_and_cannot_be_guessed(self):
        self.pane["status"] = "等确认"
        data = json.loads(self.req("GET", URL + "/m")[1])
        self.assertEqual(data["appr"]["opts"], [])
        self.assertIn("原 Codex", data["appr"]["msg"])
        self.assertEqual(self.post("choose", {"n": 1, "approval_token": "guessed"})[0], 409)
