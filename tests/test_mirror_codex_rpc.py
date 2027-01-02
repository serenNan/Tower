"""Codex Unix WebSocket：mask、分页、通知、分片和失败边界全用假 socket。"""
import base64
import hashlib
import json
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.ai_codex.rpc as rpc


def frame(obj, op=1, final=True):
    data = json.dumps(obj).encode() if not isinstance(obj, bytes) else obj
    n = len(data)
    head = bytes([(0x80 if final else 0) | op])
    head += bytes([n]) if n < 126 else bytes([126]) + struct.pack('>H', n)
    return head + data


class Socket:
    def __init__(self, incoming):
        key = base64.b64encode(b'k' * 16).decode()
        accept = base64.b64encode(hashlib.sha1((key + rpc.GUID).encode()).digest()).decode()
        self.data = bytearray(('HTTP/1.1 101 Switching Protocols\r\n'
                              f'Sec-WebSocket-Accept: {accept}\r\n\r\n').encode() + incoming)
        self.sent, self.closed = [], False

    def settimeout(self, timeout):
        assert timeout > 0

    def connect(self, path):
        self.path = path

    def recv(self, n):
        # 故意短读，验证不能假定一次 recv 收齐一帧。
        out = bytes(self.data[:min(n, 7)])
        del self.data[:len(out)]
        return out

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True


class RpcTests(unittest.TestCase):
    def fake(self, frames):
        sock = Socket(frame({'id': 1, 'result': {}}) + frames)
        self.enterContext(mock.patch.object(rpc.socket, 'socket', return_value=sock))
        self.enterContext(mock.patch.object(rpc.os, 'urandom', side_effect=lambda n: b'k' * n))
        return sock

    def test_loaded_paginates_then_metadata_reads_only_with_masked_frames(self):
        sock = self.fake(frame({'id': 2, 'result': {'data': ['a'], 'nextCursor': 'next'}})
                         + frame({'id': 3, 'result': {'data': ['a', 'b'], 'nextCursor': None}})
                         + frame({'id': 4, 'result': {'thread': {'id': 'a'}}})
                         + frame({'id': 5, 'result': {'thread': {'id': 'b'}}}))
        self.assertEqual(rpc.loaded(), [{'id': 'a'}, {'id': 'b'}])
        self.assertTrue(sock.closed)
        messages = []
        for data in sock.sent[1:]:
            self.assertTrue(data[1] & 0x80)
            n, off = data[1] & 127, 2
            if n == 126:
                n, off = struct.unpack('>H', data[2:4])[0], 4
            mask, payload = data[off:off + 4], data[off + 4:]
            messages.append(json.loads(bytes(v ^ mask[i % 4] for i, v in enumerate(payload))))
        self.assertEqual([m['method'] for m in messages],
                         ['initialize', 'initialized', 'thread/loaded/list', 'thread/loaded/list', 'thread/read', 'thread/read'])
        self.assertEqual(messages[-1]['params'], {'threadId': 'b', 'includeTurns': False})

    def test_fragment_ping_and_notification(self):
        data = json.dumps({'id': 2, 'result': {'data': []}}).encode()
        sock = self.fake(frame({'method': 'notice'}) + frame(data[:12], final=False)
                         + frame(b'ping', op=9) + frame(data[12:], op=0))
        self.assertEqual(rpc.loaded(), [])
        self.assertTrue(any(data[0] == 0x8a for data in sock.sent[1:]))

    def test_invalid_json_closes_and_returns_unknown(self):
        sock = self.fake(frame(b'{broken'))
        self.assertIsNone(rpc.loaded())
        self.assertTrue(sock.closed)

    def test_rpc_error_does_not_return_partial_results(self):
        sock = self.fake(frame({'id': 2, 'result': {'data': ['a']}})
                         + frame({'id': 3, 'error': {'message': 'gone'}}))
        self.assertIsNone(rpc.loaded())
        self.assertTrue(sock.closed)

    def test_repeated_cursor_fails(self):
        self.fake(frame({'id': 2, 'result': {'data': [], 'nextCursor': 'same'}})
                  + frame({'id': 3, 'result': {'data': [], 'nextCursor': 'same'}}))
        self.assertIsNone(rpc.loaded())

    def test_oversized_frame_rejected_before_read(self):
        self.fake(bytes([0x81, 127]) + struct.pack('>Q', rpc.MAX_BYTES + 1))
        self.assertIsNone(rpc.loaded())

    def test_notification_budget(self):
        self.fake(frame({'method': 'notice'}) * 65)
        self.assertIsNone(rpc.loaded())

    def test_connection_failure_is_unknown(self):
        with mock.patch.object(rpc.socket, 'socket', side_effect=OSError):
            self.assertIsNone(rpc.loaded())

    def test_total_deadline_stops_even_with_small_notifications(self):
        sock = self.fake(frame({'id': 2, 'result': {'data': []}}))
        with mock.patch.object(rpc.time, 'monotonic', side_effect=[0, 1, 10]):
            self.assertIsNone(rpc.loaded())
        self.assertTrue(sock.closed)

    def test_write_rpc_is_not_exposed(self):
        client = rpc.Client.__new__(rpc.Client)
        with self.assertRaises(ValueError):
            client.request('turn/start', {'threadId': 'a'})

    def test_server_request_with_same_id_is_not_mistaken_for_ack(self):
        sock = self.fake(frame({'id': 2, 'method': 'item/commandExecution/requestApproval', 'params': {}})
                         + frame({'id': 2, 'result': {'data': []}}))
        self.assertEqual(rpc.loaded(), [])
        self.assertEqual(len(sock.sent), 4)  # 只初始化及只读查询，不代替 App 回审批。

    def test_outbound_frames_support_64bit_length_and_have_a_size_bound(self):
        import threading
        client = rpc.Client.__new__(rpc.Client)
        client.sock, client.end = mock.Mock(), float('inf')
        client.write_lock = threading.RLock()
        client._send(b'x' * 70000)
        data = client.sock.sendall.call_args.args[0]
        self.assertEqual(data[:2], b'\x81\xff')
        self.assertEqual(struct.unpack('>Q', data[2:10])[0], 70000)
        client.sock.sendall.reset_mock()
        with self.assertRaises(ValueError):
            client._send(b'x' * (rpc.MAX_BYTES + 1))
        client.sock.sendall.assert_not_called()


if __name__ == '__main__':
    unittest.main()
