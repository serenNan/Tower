"""桌面文本发送只连接临时假 Unix daemon，不向用户线程发送测试消息。"""
import base64
import copy
import hashlib
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.ai_codex.input as ci
import tower_plugins.ai_codex.rpc as rpc
import tower_plugins.ai_codex.desktop as desktop
import tower_app.features.web.chat.mirror_draft as mirror_draft

SID = '00000000-0000-4000-8000-000000000111'
TURN = '00000000-0000-4000-8000-000000000222'
PANE = dict(id='codex:' + SID, sid=SID, agent='codex', source='desktop', readonly=True)
THREAD = dict(id=SID, source='vscode', parentThreadId=None,
              canAcceptDirectInput=True, status={'type': 'idle'})


def exact(conn, n):
    out = bytearray()
    while len(out) < n:
        data = conn.recv(n - len(out))
        if not data:
            raise EOFError
        out.extend(data)
    return bytes(out)


class FakeDaemon:
    """真实 Unix socket 和 WS 帧，只有 thread/read 和 turn/start 的假响应。"""
    def __init__(self, metadata=None, mode='ok', turns=None):
        self.metadata = copy.deepcopy(THREAD if metadata is None else metadata)
        self.mode, self.requests, self.writes, self.errors = mode, [], [], []
        self.turns = copy.deepcopy(turns if turns is not None else [dict(id=TURN, status='inProgress', items=[])])

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cdx-input-')
        self.path = str(Path(self.tmp.name) / 's')
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.settimeout(2)
        self.listener.bind(self.path)
        self.listener.listen(1)
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()
        self.env = mock.patch.dict(os.environ, {'TOWER_CODEX_SOCKET': self.path})
        self.env.start()
        return self

    def __exit__(self, *args):
        owned = sys.modules.get('tower_plugins.ai_codex.owned')
        if owned:
            owned.shutdown()
        self.env.stop()
        self.listener.close()
        self.worker.join(2)
        self.tmp.cleanup()
        if self.worker.is_alive() or self.errors:
            raise AssertionError('Fake daemon did not finish cleanly: ' + repr(self.errors))

    def run(self):
        try:
            conn, _ = self.listener.accept()
            with conn:
                conn.settimeout(1)
                self.handshake(conn)
                while True:
                    req = self.read(conn)
                    self.requests.append(req)
                    if req['method'] == 'initialized':
                        continue
                    if req['method'] in ('turn/start', 'turn/steer', 'turn/interrupt'):
                        self.writes.append(req)
                        if self.mode in ('drop', 'wrong_id'):
                            if self.mode == 'wrong_id':
                                self.reply(conn, req['id'] + 10, {'turn': {'id': TURN}})
                            return
                        if self.mode == 'timeout':
                            threading.Event().wait(0.2)
                            return
                        if self.mode == 'error':
                            self.reply(conn, req['id'], None, {'code': -32000, 'message': 'sensitive details'})
                            continue
                        value = self.accepted(req['method'])
                        self.reply(conn, req['id'], (None if req['method'] == 'turn/interrupt' else {}) if self.mode == 'bad_ack' else value)
                    else:
                        value = ({'thread': self.metadata} if req['method'] == 'thread/read' else
                                 {'data': self.turns, 'nextCursor': 'older'} if req['method'] == 'thread/turns/list' else {})
                        self.reply(conn, req['id'], value)
        except (OSError, EOFError):
            pass
        except Exception as ex:
            self.errors.append(str(ex))

    def accepted(self, method):
        if method == 'turn/interrupt':
            return {}
        if method == 'turn/steer':
            return {'turnId': 'different-turn' if self.mode == 'wrong_turn' else TURN}
        return {'turn': {'id': 'turn-test-1' if self.mode == 'non_uuid' else TURN,
                         'status': 'inProgress', 'items': []}}

    def handshake(self, conn):
        data = bytearray()
        while not data.endswith(b'\r\n\r\n'):
            data.extend(exact(conn, 1))
        key = next(line.split(':', 1)[1].strip() for line in data.decode().splitlines()
                   if line.lower().startswith('sec-websocket-key:'))
        accept = base64.b64encode(hashlib.sha1((key + rpc.GUID).encode()).digest()).decode()
        conn.sendall(('HTTP/1.1 101 Switching Protocols\r\n'
                      f'Sec-WebSocket-Accept: {accept}\r\n\r\n').encode())

    def read(self, conn):
        head = exact(conn, 2)
        assert head[1] & 0x80, 'Client frame must be masked'
        n = head[1] & 127
        if n in (126, 127):
            n = struct.unpack('>H' if n == 126 else '>Q', exact(conn, 2 if n == 126 else 8))[0]
        mask, data = exact(conn, 4), exact(conn, n)
        return json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def reply(self, conn, request_id, result, error=None):
        data = json.dumps(dict(id=request_id, **({'error': error} if error else {'result': result}))).encode()
        conn.sendall(bytes([0x81, len(data)]) + data if len(data) < 126 else
                     bytes([0x81, 126]) + struct.pack('>H', len(data)) + data)


class CapabilitiesTests(unittest.TestCase):
    def test_idle_supported_but_busy_keeps_draft_capability(self):
        c = ci.capabilities(THREAD)
        self.assertTrue(c['send_supported'])
        self.assertTrue(c['can_send'])
        for status in ({'type': 'active', 'activeFlags': ['waitingOnApproval']},
                       {'type': 'notLoaded'}, {'type': 'systemError'}, {'type': 'unknown'}):
            with self.subTest(status=status):
                c = ci.capabilities(dict(THREAD, status=status))
                self.assertTrue(c['send_supported'])
                self.assertFalse(c['can_send'])
                self.assertTrue(c['send_reason'])

    def test_only_exact_true_and_independent_threads_support_input(self):
        for field in ({'canAcceptDirectInput': None}, {'canAcceptDirectInput': False},
                      {'canAcceptDirectInput': 'true'}, {'canAcceptDirectInput': 1},
                      {'parentThreadId': TURN}, {'source': {'subAgent': {}}}, {'source': 'subagent'}):
            with self.subTest(field=field):
                self.assertFalse(ci.capabilities(dict(THREAD, **field))['send_supported'])

    def test_desktop_snapshot_preserves_readonly_and_send_capabilities(self):
        pane = desktop.convert(dict(THREAD, path=f'/tmp/rollout-{SID}.jsonl'))
        self.assertTrue(pane['readonly'])
        self.assertTrue(pane['can_send'])


class SendTests(unittest.TestCase):
    def test_idle_sends_once_with_exact_thread_and_no_configuration_overrides(self):
        with FakeDaemon() as server:
            code, text = ci.send(PANE, '你好\n继续')
        self.assertEqual(code, 202, text)
        self.assertEqual(len(server.writes), 1)
        params = server.writes[0]['params']
        self.assertEqual(set(params), {'threadId', 'input', 'clientUserMessageId'})
        self.assertEqual(params['threadId'], SID)
        self.assertEqual(params['input'], [{'type': 'text', 'text': '你好\n继续'}])
        self.assertRegex(params['clientUserMessageId'], r'^[0-9a-f-]{36}$')
        self.assertEqual([r['method'] for r in server.requests], ['initialize', 'initialized', 'thread/read', 'turn/start'])

    def test_fresh_busy_or_changed_identity_never_writes(self):
        for field, expected in [({'id': TURN}, 403), ({'canAcceptDirectInput': False}, 403),
                                ({'parentThreadId': TURN}, 403), ({'source': {'subAgent': {}}}, 403),
                                ({'status': {'type': 'active', 'activeFlags': ['waitingOnUserInput']}}, 409)]:
            with self.subTest(field=field), FakeDaemon(dict(THREAD, **field)) as server:
                self.assertEqual(ci.send(dict(PANE, can_send=True), '消息')[0], expected)
            self.assertEqual(server.writes, [])

    def test_accepted_opaque_turn_id_need_not_be_a_uuid(self):
        with FakeDaemon(mode='non_uuid') as server:
            code, text = ci.send(PANE, '消息')
        self.assertEqual(code, 202, text)
        self.assertEqual(len(server.writes), 1)

    def test_known_rejection_is_not_unknown_and_does_not_leak_raw_error(self):
        with FakeDaemon(mode='error') as server:
            code, text = ci.send(PANE, '消息')
        self.assertEqual(code, 409)
        self.assertNotIn('sensitive', text)
        self.assertEqual(len(server.writes), 1)

    def test_write_disconnect_timeout_or_bad_ack_is_unknown_without_retry(self):
        for mode in ('drop', 'timeout', 'bad_ack', 'wrong_id'):
            with self.subTest(mode=mode), FakeDaemon(mode=mode) as server, mock.patch.object(ci, 'TIMEOUT', 0.1):
                code, text = ci.send(PANE, '消息')
                self.assertEqual(code, 504, (mode, text))
                self.assertIn('确认', text)
            self.assertEqual(len(server.writes), 1)

    def test_unavailable_before_write_is_known_unsent(self):
        with mock.patch.dict(os.environ, {'TOWER_CODEX_SOCKET': '/tmp/tower-nonexistent-codex.sock'}):
            code, text = ci.send(PANE, '消息')
        self.assertEqual(code, 502)
        self.assertIn('未发送', text)

    def test_invalid_text_and_pane_rejected_before_connection(self):
        with mock.patch.object(rpc, 'Client') as connect:
            for text in ('', 'x' * 4001, None):
                self.assertEqual(ci.send(PANE, text)[0], 400)
            self.assertEqual(ci.send(dict(PANE, id='codex:' + TURN), '消息')[0], 400)
            self.assertEqual(ci.send(dict(PANE, source='other'), '消息')[0], 403)
        connect.assert_not_called()

    def test_parallel_send_refused_instead_of_waiting_or_repeating(self):
        ready, done = threading.Event(), threading.Event()
        def hold():
            with mirror_draft.pane_lock(PANE['id']):
                ready.set()
                done.wait(1)
        worker = threading.Thread(target=hold)
        worker.start()
        ready.wait(1)
        try:
            with mock.patch.object(rpc, 'Client') as connect:
                self.assertEqual(ci.send(PANE, '消息')[0], 409)
            connect.assert_not_called()
        finally:
            done.set()
            worker.join(1)

    def test_maximum_unicode_text_is_supported(self):
        with FakeDaemon() as server:
            self.assertEqual(ci.send(PANE, '\U0001f600' * 4000)[0], 202)
        self.assertEqual(len(server.writes), 1)


if __name__ == '__main__':
    unittest.main()
