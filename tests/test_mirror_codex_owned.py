"""新建轮的真实假 WS 审批生命周期；不连接用户 daemon。"""
import socket
import threading
import time
import unittest

from tests.test_mirror_codex_input import FakeDaemon, PANE, SID, TURN
import tower_plugins.ai_codex.input as input_api
import tower_plugins.ai_codex.owned as owned


def wait_for(fn):
    end = time.monotonic() + 1.5
    while time.monotonic() < end:
        result = fn()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("owned approval fixture timed out")


class ApprovalDaemon(FakeDaemon):
    def __init__(self, scenario="approve", method="item/commandExecution/requestApproval"):
        super().__init__()
        self.scenario, self.method, self.responses = scenario, method, []
        self.responded = threading.Event()

    def run(self):
        try:
            conn, _ = self.listener.accept()
            with conn:
                conn.settimeout(1)
                self.handshake(conn)
                while True:
                    request = self.read(conn)
                    if "method" not in request:
                        self.responses.append(request)
                        self.responded.set()
                        self.reply_event(conn, "turn/completed", dict(threadId=SID, turn={"id": TURN}))
                        return
                    self.requests.append(request)
                    method = request["method"]
                    if method == "initialized":
                        continue
                    if method != "turn/start":
                        self.reply(conn, request["id"], {"thread": self.metadata} if method == "thread/read" else {})
                        continue
                    self.writes.append(request)
                    params = dict(threadId=SID, turnId=TURN, itemId="item-a", command="echo approval", reason="test")
                    if self.method == "item/tool/requestUserInput":
                        params["questions"] = [dict(id="question-a", header="选择", question="选哪个？",
                                                    options=[dict(label="A", description="first"), dict(label="B", description="second")])]
                    if self.method == "item/tool/call":
                        params.update(callId="tool-call", tool="unsupported_dynamic_tool", arguments={})
                    event = dict(id=request["id"], method=self.method, params=params)
                    self.reply_raw(conn, event)  # 与客户端同 id，且故意早于 start ACK。
                    self.reply(conn, request["id"], {"turn": {"id": TURN}})
                    if self.scenario == "resolved":
                        self.reply_event(conn, "serverRequest/resolved", dict(threadId=SID, requestId=request["id"]))
                    if self.scenario == "drop":
                        return
        except (OSError, EOFError):
            pass
        except Exception as error:
            self.errors.append(str(error))

    def reply_raw(self, conn, value):
        import json
        import struct
        data = json.dumps(value).encode()
        conn.sendall(bytes([0x81, len(data)]) + data if len(data) < 126 else b"\x81\x7e" + struct.pack(">H", len(data)) + data)

    def reply_event(self, conn, method, params):
        self.reply_raw(conn, dict(method=method, params=params))


class OwnedTests(unittest.TestCase):
    def setUp(self):
        owned.shutdown()

    def start(self, **kwargs):
        daemon = self.enterContext(ApprovalDaemon(**kwargs))
        self.addCleanup(owned.shutdown)
        self.assertEqual(input_api.send(PANE, "test owned turn")[0], 202)
        return daemon

    def test_pre_ack_request_survives_and_only_matching_token_can_respond_once(self):
        daemon = self.start()
        card = wait_for(lambda: owned.snapshot(PANE))
        self.assertTrue(card["opts"])
        token = card["approval_token"]
        self.assertEqual(owned.choose(PANE, dict(n=1, approval_token="wrong"))[0], 409)
        self.assertEqual(owned.choose(dict(PANE, sid="another-thread"), dict(n=1, approval_token=token))[0], 409)
        before = owned.stamp()
        self.assertEqual(owned.choose(PANE, dict(n=1, approval_token=token))[0], 202)
        self.assertNotEqual(owned.stamp(), before)
        self.assertIn(owned.choose(PANE, dict(n=1, approval_token=token))[0], (409,))
        self.assertTrue(daemon.responded.wait(1))
        self.assertEqual(daemon.responses, [{"id": 3, "result": {"decision": "accept"}}])
        wait_for(lambda: PANE["id"] not in owned._OWNED)

    def test_resolve_and_disconnect_invalidate_old_controls(self):
        daemon = self.start(scenario="resolved")
        wait_for(lambda: any(r.get("method") == "turn/start" for r in daemon.requests))
        wait_for(lambda: not owned.snapshot(PANE))
        self.assertEqual(owned.choose(PANE, dict(n=1, approval_token="old"))[0], 409)
        self.assertEqual(daemon.responses, [])

    def test_unknown_dynamic_tool_is_explicit_without_execution_or_approval(self):
        daemon = self.start(method="item/tool/call")
        card = wait_for(lambda: owned.snapshot(PANE))
        self.assertEqual(card["opts"], [])
        self.assertIn("不受支持", card["msg"])
        self.assertTrue(daemon.responded.wait(1))
        self.assertFalse(daemon.responses[0]["result"]["success"])
        self.assertIn("原 Codex 宿主", daemon.responses[0]["result"]["contentItems"][0]["text"])

    def test_user_input_answers_are_bound_to_original_question_ids(self):
        daemon = self.start(method="item/tool/requestUserInput")
        card = wait_for(lambda: owned.snapshot(PANE))
        code, _ = owned.choose(PANE, dict(approval_token=card["approval_token"], multi=[2], q="选哪个？"))
        self.assertEqual(code, 202)
        self.assertTrue(daemon.responded.wait(1))
        self.assertEqual(daemon.responses[0]["result"], {"answers": {"question-a": {"answers": ["B"]}}})

    def test_old_reader_cannot_delete_new_connection_for_same_pane(self):
        class Client:
            def __init__(self):
                self.sock, self.peer = socket.socketpair()
            def close(self):
                self.sock.close()
            def take_events(self):
                return []
        old, new = Client(), Client()
        self.addCleanup(old.peer.close)
        self.addCleanup(new.peer.close)
        self.addCleanup(owned.shutdown)
        self.assertTrue(owned.adopt(PANE, old, "old-turn"))
        previous = owned._OWNED[PANE["id"]]
        self.assertTrue(owned.adopt(PANE, new, "new-turn"))
        previous.finish("old reader error")
        self.assertIs(owned._OWNED[PANE["id"]].client, new)
        self.assertNotIn(PANE["id"], owned._ISSUES)
