"""桥接发现与投递；不向任何真实会话发送消息。"""
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.messages import bridge
import tower_app.features.web.chat.mirror_send as mirror_send

PANE = {"id": "w1:p2", "sid": "oc-session", "agent": "opencode", "name": "OC", "status": "空闲", "terminal_id": "term-fixture", "workspace_id": "w1", "tab_id": "t1"}
PEER = {"session_id": "oc-session", "name": "OC", "runtime": "opencode",
        "pane": "w1:p2", "status": "空闲", "terminal_id": "term-fixture", "workspace_id": "w1", "tab_id": "t1"}


class TestBridge(unittest.TestCase):
    def snapshot(self, panes):
        return mock.patch.object(bridge.mirror_sessions, "identities", return_value=panes)

    def test_snapshot_handles_unavailable_empty_and_runtime(self):
        with self.snapshot(None):
            self.assertIsNone(bridge.snapshot())
        with self.snapshot([]):
            self.assertEqual(bridge.snapshot(), [])
        with self.snapshot([("Tower", [PANE, {**PANE, "agent": "unknown"}])]):
            self.assertEqual(bridge.snapshot(), [PEER])

    def test_send_reuses_mirror_guards_and_does_not_claim_read(self):
        with self.snapshot([("Tower", [PANE])]), mock.patch.object(
                bridge.mirror_sessions, "send", return_value=(202, "已发送")) as send:
            got = bridge.deliver(PEER, "Tower hello")
        self.assertEqual(got, {"status": "submitted", "detail": "已投递终端·待确认（非TUI提交回执）"})
        send.assert_called_once_with("w1:p2", "Tower hello")
        self.assertNotIn("read", got)

    def test_reused_pane_rejects_without_send(self):
        for pane in ({**PANE, "sid": "new-session"}, {**PANE, "agent": "claude"},
                     {**PANE, "id": "w1:p3"}):
            with self.subTest(pane=pane), self.snapshot([("Tower", [pane])]), mock.patch.object(
                    bridge.mirror_sessions, "send") as send:
                self.assertEqual(bridge.deliver(PEER, "hello")["status"], "failed")
                send.assert_not_called()

    def test_offline_and_unavailable_remain_queued(self):
        for panes in ([], None):
            with self.subTest(panes=panes), self.snapshot(panes), mock.patch.object(
                    bridge.mirror_sessions, "send") as send:
                self.assertEqual(bridge.deliver(PEER, "hello")["status"], "queued")
                send.assert_not_called()

    def test_blocked_timeout_and_failures_map_separately(self):
        for code, expected in ((409, "failed"), (504, "unknown"), (502, "unknown"), (404, "queued")):
            with self.subTest(code=code), self.snapshot([("Tower", [PANE])]), mock.patch.object(
                    bridge.mirror_sessions, "send", return_value=(code, "reason")):
                self.assertEqual(bridge.deliver(PEER, "hello")["status"], expected)

    def test_connection_lost_after_write_remains_unknown(self):
        lost = mock.Mock(returncode=1, stdout="", stderr="connection lost after write")
        with self.snapshot([("Tower", [PANE])]), mock.patch.object(
                bridge.mirror_sessions, "send", side_effect=mirror_send._send), mock.patch.object(
                mirror_send.subprocess, "run", return_value=lost) as run:
            result = bridge.deliver(PEER, "Tower hello")
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(run.call_count, 1)

    def test_invalid_input_never_sends(self):
        for text in ("", "!shell", "/exit", "x" * 4001, None):
            with self.subTest(text=text), mock.patch.object(bridge.mirror_sessions, "send") as send:
                self.assertEqual(bridge.deliver(PEER, text)["status"], "failed")
                send.assert_not_called()

    def test_main_emits_only_json_on_stdout(self):
        stdin, stdout = io.StringIO(json.dumps({"recipient": PEER, "text": "hello"})), io.StringIO()
        with mock.patch.object(bridge, "deliver", return_value={"status": "submitted", "detail": "ok"}):
            self.assertEqual(bridge.main(["send"], stdin=stdin, stdout=stdout), 0)
        self.assertEqual(json.loads(stdout.getvalue()), {"status": "submitted", "detail": "ok"})

    def test_main_bad_or_oversized_json_is_rejected_without_delivery(self):
        for text in ("{", "x" * 20000, "{}", "[]",
                     json.dumps({"recipient": PEER, "text": "hello"}) + " " * 20000):
            with self.subTest(size=len(text)), mock.patch.object(bridge, "deliver") as deliver:
                stdout = io.StringIO()
                self.assertEqual(bridge.main(["send"], stdin=io.StringIO(text), stdout=stdout), 1)
                self.assertEqual(json.loads(stdout.getvalue())["status"], "failed")
                deliver.assert_not_called()

    def test_main_deliver_exception_is_unknown_not_failed(self):
        for exc in (ValueError("回执解析失败"), TypeError("x")):
            stdin, stdout = io.StringIO(json.dumps({"recipient": PEER, "text": "hello"})), io.StringIO()
            with self.subTest(exc=exc), mock.patch.object(bridge, "deliver", side_effect=exc):
                self.assertEqual(bridge.main(["send"], stdin=stdin, stdout=stdout), 0)
            self.assertEqual(json.loads(stdout.getvalue())["status"], "unknown")


class TestMirrorTimeout(unittest.TestCase):
    def test_prompt_timeout_is_unknown_not_generic_failed(self):
        with mock.patch.object(mirror_send.subprocess, "run", side_effect=subprocess.TimeoutExpired(["herdr"], 15)):
            self.assertEqual(mirror_send._send("w1:p2", "hello")[0], 504)

    def test_missing_herdr_is_still_failed(self):
        with mock.patch.object(mirror_send.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(mirror_send._send("w1:p2", "hello")[0], 502)
