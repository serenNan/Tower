"""跨进程投递适配；所有镜像/Herdr 调用均 mock。"""
import http.client
import io
import json
import subprocess
import unittest
from unittest import mock

from tower_plugins.messages import transport


PEER = {"session_id": "oc-session", "name": "OC", "runtime": "opencode",
        "pane": "w1:p2", "status": "空闲"}


class TestTransport(unittest.TestCase):
    def setUp(self):
        self.transport = transport.Transport()

    def run_result(self, payload, code=0):
        return mock.Mock(returncode=code, stdout=json.dumps(payload), stderr="")

    def test_snapshot_preserves_unavailable_and_empty(self):
        for payload in (None, []):
            with self.subTest(payload=payload), mock.patch.object(
                    transport.subprocess, "run", return_value=self.run_result(payload)):
                self.assertEqual(self.transport.snapshot(), payload)

    def test_snapshot_filters_supported_runtime_without_guessing(self):
        payload = [PEER, {**PEER, "runtime": "unknown"}]
        with mock.patch.object(transport.subprocess, "run", return_value=self.run_result(payload)):
            self.assertEqual(self.transport.snapshot(), [PEER])

    def test_bad_snapshot_is_unavailable(self):
        for out in ("bad", "{}", '[{"runtime":"codex"}]'):
            with self.subTest(out=out), mock.patch.object(transport.subprocess, "run",
                    return_value=mock.Mock(returncode=0, stdout=out, stderr="")):
                self.assertIsNone(self.transport.snapshot())

    def test_roster_asks_the_local_server_first(self):
        rows = [{"pane": "w1:p2", "sid": "oc-session", "agent": "opencode", "name": "OC", "status": "空闲"}]
        bound = {"pane": "w1:p3", "sid": "steward", "agent": "claude", "name": "管家"}
        view = {"candidates": rows, "session": bound}
        with mock.patch.object(transport.LOCAL, "open", return_value=io.BytesIO(json.dumps({"view": view}).encode())), \
                mock.patch.object(transport.subprocess, "run") as run:
            peers = self.transport.roster()
        self.assertEqual([(peer["pane"], peer["session_id"], peer["runtime"]) for peer in peers],
                         [("w1:p2", "oc-session", "opencode"), ("w1:p3", "steward", "claude")])
        run.assert_not_called()

    def test_roster_falls_back_when_the_server_cannot_answer(self):
        empty = json.dumps({"view": {"candidates": [], "session": None}}).encode()
        for reply in (OSError("refused"), http.client.IncompleteRead(b""), io.BytesIO(b"<html>"), io.BytesIO(b"{}"), io.BytesIO(empty)):
            opened = {"side_effect": reply} if isinstance(reply, Exception) else {"return_value": reply}
            with self.subTest(reply=reply), mock.patch.object(transport.LOCAL, "open", **opened), \
                    mock.patch.object(transport.subprocess, "run", return_value=self.run_result([PEER])):
                self.assertEqual(self.transport.roster(), [PEER])

    def test_message_uses_stdin_json_and_no_shell(self):
        text = 'Tower message\n!$(touch nope) "引号"'
        with mock.patch.object(transport.subprocess, "run", return_value=self.run_result(
                {"status": "submitted", "detail": "accepted"})) as run:
            self.assertEqual(self.transport.deliver(PEER, text)["status"], "submitted")
        args, kw = run.call_args
        self.assertIsInstance(args[0], list)
        self.assertNotIn(text, args[0])
        self.assertEqual(json.loads(kw["input"]), {"recipient": PEER, "text": text})
        self.assertFalse(kw.get("shell", False))

    def test_send_timeout_and_bad_receipt_remain_unknown(self):
        cases = [subprocess.TimeoutExpired(["bridge"], 30),
                 self.run_result({"status": "read", "detail": "invalid"}),
                 mock.Mock(returncode=1, stdout="", stderr="lost response")]
        for case in cases:
            kwargs = {"side_effect": case} if isinstance(case, Exception) else {"return_value": case}
            with self.subTest(case=case), mock.patch.object(transport.subprocess, "run", **kwargs) as run:
                self.assertEqual(self.transport.deliver(PEER, "hello")["status"], "unknown")
                self.assertEqual(run.call_count, 1)

    def test_bridge_not_started_is_failed(self):
        with mock.patch.object(transport.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(self.transport.deliver(PEER, "hello")["status"], "failed")


class PendingTransportTest(unittest.TestCase):
    def test_explicit_null_sid_is_discovered_but_empty_or_missing_is_not(self):
        for state, valid in ((None, True), ('', False)):
            payload = [{**PEER, 'session_id': state}]
            with mock.patch.object(transport.subprocess, 'run', return_value=mock.Mock(
                    returncode=0, stdout=json.dumps(payload), stderr='')):
                out = transport.Transport().snapshot()
            self.assertEqual(out is not None, valid)
