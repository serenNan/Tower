"""桌面 Codex 只开放文本发送；所有 daemon 写入均由 mock 替代。"""
import http.client
import json
from unittest import mock
import tower_app.features.web.chat.mirror_panel as _docs_panel
from urllib.parse import unquote

from tests.test_mirror_server import Base, KEY, srv
import tower_app.features.web.core.mirror_routes_s as mirror_routes_s

SID = "01a17113-8da2-7ad3-861e-48583aac7e56"
PID = "codex:" + SID
URL = "/s/codex%3A" + SID
PANE = dict(id=PID, sid=SID, agent="codex", source="desktop", readonly=True,
            name="Codex", status="空闲", color="#8b8d98", can_send=True, send_supported=True, send_reason="")


class TestDesktopSendRoutes(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [PANE])]))
        import tower_plugins.ai_codex.input as codex_input
        self.input = mock.Mock()
        self.input.send = self.enterContext(mock.patch.object(codex_input, "send", return_value=(202, "已发送")))
        self.terminal = self.enterContext(mock.patch.object(srv.sess.mirror_send, "send"))

    def post(self, action, body, token=None):
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request("POST", URL + "/" + action, json.dumps(body),
                     {"Origin": "http://" + self.host, "X-Board-Token": token or srv.csrf(KEY),
                      "Content-Type": "application/json"})
        response = conn.getresponse()
        result = response.status, response.read().decode(), dict(response.getheaders())
        conn.close()
        return result

    def test_send_dispatches_exact_selected_thread_with_normal_optimistic_key(self):
        code, text, headers = self.post("send", {"text": "  继续\n下一步  "})
        self.assertEqual((code, text), (202, "已投递终端·待确认"))
        self.assertEqual(unquote(headers["X-Raw"]), srv.sess.raw_key("继续\n下一步"))
        self.input.send.assert_called_once_with(PANE, "继续\n下一步")
        self.terminal.assert_not_called()

    def test_other_desktop_actions_still_rejected_even_if_readonly_flag_is_false(self):
        pane = dict(PANE, readonly=False)
        with mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [pane])]), \
                mock.patch.object(mirror_routes_s.upload, "handle") as upload, \
                mock.patch("subprocess.run") as run:
            for action in ("key", "undo", "background"):
                self.assertEqual(self.post(action, {"text": "继续"})[0], 403, action)
        upload.assert_not_called()
        run.assert_not_called()
        self.input.send.assert_not_called()

    def test_errors_are_returned_without_retry_or_success_key(self):
        for code, message in ((409, "会话忙，请等待完成"), (403, "子任务不可发送"),
                              (503, "Codex 未连接"), (504, "结果未知，可能已送达，请先核对")):
            with self.subTest(code=code):
                self.input.send.reset_mock()
                self.input.send.return_value = (code, message)
                got = self.post("send", {"text": "继续"})
                self.assertEqual(got[:2], (code, message))
                self.assertNotIn("X-Raw", got[2])
                self.input.send.assert_called_once_with(PANE, "继续")
        self.terminal.assert_not_called()

    def test_bad_body_and_csrf_never_dispatch(self):
        for body in ({"text": ""}, {"text": 123}, {"text": "x", "request_id": "extra"}, {"text": "x" * 4001}):
            self.assertEqual(self.post("send", body)[0], 400)
        self.assertEqual(self.post("send", {"text": "继续"}, token="wrong")[0], 403)
        self.input.send.assert_not_called()

    def test_cached_capability_does_not_authorize_or_suppress_fresh_dispatch(self):
        pane = dict(PANE, can_send=False)
        with mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [pane])]):
            self.assertEqual(self.post("send", {"text": "继续"})[0], 202)
        self.input.send.assert_called_once_with(pane, "继续")

    def test_desktop_bang_is_literal_text_and_never_a_shell_command(self):
        self.assertEqual(self.post("send", {"text": "! 这是普通文本"})[0], 202)
        self.input.send.assert_called_once_with(PANE, "! 这是普通文本")
        self.terminal.assert_not_called()

    def test_hidden_child_is_not_a_send_target(self):
        with mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [])]):
            self.assertEqual(self.post("send", {"text": "继续"})[0], 404)
        self.input.send.assert_not_called()


class TestDesktopCapabilities(Base):
    def test_feed_preserves_live_send_capabilities(self):
        pane = dict(PANE, can_send=False, send_reason="会话正在运行")
        with mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [pane])]), \
                mock.patch.object(srv.sess, "_msgs", return_value=(None, [], None)), \
                mock.patch.object(srv.sess, "_enrich"), mock.patch.object(srv.sess.mc, "warm"), \
                mock.patch.object(_docs_panel, "render", return_value=("", False, False, "")), \
                mock.patch.object(srv.sess.mirror_list, "side", return_value=""):
            data = srv.sess.feed(PID)
        self.assertTrue(data["send_supported"])
        self.assertFalse(data["can_send"])
        self.assertEqual(data["send_reason"], "会话正在运行")
