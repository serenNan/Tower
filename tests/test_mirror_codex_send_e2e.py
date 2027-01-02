"""真实 HTTP→Unix WebSocket 假 daemon；不连接或写入用户的 Codex。"""
import http.client
import json
import os
from pathlib import Path
from unittest import mock

from tests.test_mirror_server import Base, KEY, srv
from tests.test_mirror_codex_input import FakeDaemon, PANE, SID, THREAD, TURN


class TestDesktopSendE2E(Base):
    def daemon(self, **kwargs):
        daemon = self.enterContext(FakeDaemon(**kwargs))
        pane = dict(PANE, name="Codex", can_attach=True)
        self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [pane])]))
        return daemon

    def post(self, action, body, filename=None):
        conn = http.client.HTTPConnection(self.host, timeout=5)
        headers = {"Origin": "http://" + self.host, "X-Board-Token": srv.csrf(KEY), "Content-Type": "application/json"}
        if filename:
            headers["X-Filename"] = filename
        conn.request("POST", "/s/codex%3A" + SID + "/" + action, body if isinstance(body, bytes) else json.dumps(body), headers)
        response = conn.getresponse()
        result = response.status, response.read().decode()
        conn.close()
        return result

    def send(self, text="只交给选中线程", files=None):
        return self.post("send", dict(text=text, **({"files": files} if files else {})))

    def test_single_turn_start_uses_selected_thread_and_text(self):
        daemon = self.daemon()
        self.assertEqual(self.send()[0], 202)
        self.assertEqual(len(daemon.writes), 1)
        self.assertEqual(daemon.writes[0]["params"]["threadId"], SID)
        self.assertEqual(daemon.writes[0]["params"]["input"][0]["text"], "只交给选中线程")

    def test_fresh_busy_state_prevents_write(self):
        daemon = self.daemon(metadata=dict(THREAD, status={"type": "active"}))
        self.assertEqual(self.send()[0], 409)
        self.assertEqual(daemon.writes, [])

    def test_fresh_direct_input_permission_prevents_write(self):
        daemon = self.daemon(metadata=dict(THREAD, canAcceptDirectInput=False))
        self.assertEqual(self.send()[0], 403)
        self.assertEqual(daemon.writes, [])

    def test_post_write_disconnect_is_unknown_and_never_retried(self):
        daemon = self.daemon(mode="drop")
        code, text = self.send()
        self.assertEqual(code, 504)
        self.assertIn("无法确认", text)
        self.assertEqual(len(daemon.writes), 1)

    def test_explicit_daemon_rejection_is_not_success_or_retried(self):
        daemon = self.daemon(mode="error")
        self.assertEqual(self.send()[0], 409)
        self.assertEqual(len(daemon.writes), 1)

    def test_active_append_consumes_exact_current_turn_without_start_fallback(self):
        daemon = self.daemon(metadata=dict(THREAD, status={"type": "active", "activeFlags": []}))
        self.assertEqual(self.send()[0], 202)
        self.assertEqual([m["method"] for m in daemon.writes], ["turn/steer"])
        self.assertEqual(daemon.writes[0]["params"]["threadId"], SID)
        self.assertEqual(daemon.writes[0]["params"]["expectedTurnId"], TURN)

    def test_stop_targets_exact_thread_and_active_turn(self):
        daemon = self.daemon(metadata=dict(THREAD, status={"type": "active", "activeFlags": []}))
        self.assertEqual(self.post("stop", {})[0], 202)
        self.assertEqual([m["method"] for m in daemon.writes], ["turn/interrupt"])
        self.assertEqual(daemon.writes[0]["params"], dict(threadId=SID, turnId=TURN))

    def test_stop_idle_or_completed_turn_never_interrupts(self):
        daemon = self.daemon()
        self.assertEqual(self.post("stop", {})[0], 409)
        self.assertEqual(daemon.writes, [])

    def test_stop_stale_active_turn_never_interrupts(self):
        daemon = self.daemon(metadata=dict(THREAD, status={"type": "active", "activeFlags": []}),
                             turns=[dict(id=TURN, status="completed")])
        self.assertEqual(self.post("stop", {})[0], 409)
        self.assertEqual(daemon.writes, [])

    def test_upload_files_reach_daemon_as_native_image_and_explicit_document_reference(self):
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_UPLOAD_DIR": str(self.tmp / "uploads")}))
        daemon = self.daemon()
        code, body = self.post("upload", b"image bytes", "sample.png")
        self.assertEqual(code, 200)
        image = json.loads(body)["path"]
        code, body = self.post("upload", b"document bytes", "sample.pdf")
        self.assertEqual(code, 200)
        document = json.loads(body)["path"]
        self.assertEqual(self.send("看看", [image, document])[0], 202)
        inputs = daemon.writes[0]["params"]["input"]
        self.assertEqual(inputs[1], dict(type="localImage", path=str(Path(image).resolve())))
        self.assertIn(str(Path(document).resolve()), inputs[0]["text"])

    def test_unregistered_attachment_rejected_before_connecting_to_daemon(self):
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_UPLOAD_DIR": str(self.tmp / "uploads")}))
        pane = dict(PANE, name="Codex", can_attach=True)
        self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [pane])]))
        import tower_plugins.ai_codex.rpc as mirror_codex_rpc
        with mock.patch.object(mirror_codex_rpc, "Client") as connect:
            self.assertEqual(self.send("看看", [str(self.tmp / "not-uploaded.png")])[0], 400)
        connect.assert_not_called()

    def test_image_only_has_matching_nonempty_wire_and_http_raw_key(self):
        from urllib.parse import unquote
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_UPLOAD_DIR": str(self.tmp / "uploads")}))
        daemon = self.daemon()
        code, body = self.post("upload", b"image bytes", "only.png")
        self.assertEqual(code, 200)
        path = json.loads(body)["path"]
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request("POST", "/s/codex%3A" + SID + "/send", json.dumps(dict(text="", files=[path])),
                     {"Origin": "http://" + self.host, "X-Board-Token": srv.csrf(KEY), "Content-Type": "application/json"})
        response = conn.getresponse()
        self.assertEqual(response.status, 202)
        self.assertEqual(unquote(response.getheader("X-Raw")), "[图片]")
        response.read()
        conn.close()
        self.assertEqual(daemon.writes[0]["params"]["input"],
                         [dict(type="text", text="[图片]"), dict(type="localImage", path=str(Path(path).resolve()))])
