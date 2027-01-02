"""本机 Codex daemon 的窄 Unix WebSocket 客户端：读取和显式文本 turn/start。"""
import base64
import hashlib
import json
import os
import socket
import struct
import threading
import time

TIMEOUT, MAX_BYTES, MAX_THREADS = 3.0, 2 * 1024 * 1024, 200
GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


class Rejected(ValueError):
    """服务端明确返回 RPC error，与请求写出后的未知结果分开。"""


class Client:
    def __init__(self, path, deadline, *, response_limit=MAX_BYTES):
        if type(response_limit) is not int or not MAX_BYTES <= response_limit <= 20 * 1024 * 1024:
            raise ValueError("Invalid Codex response limit")
        self.response_limit = response_limit
        self.end, self.seq = deadline, 0
        self.events, self.event_bytes, self.write_lock = [], 0, threading.RLock()
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._timeout()
            self.sock.connect(path)
            self._handshake()
            self.request('initialize', {'clientInfo': {'name': 'tower', 'version': '1'},
                                       'capabilities': {'experimentalApi': True}})
            self._send(json.dumps({'method': 'initialized'}).encode())
        except Exception:
            self.close()
            raise

    def close(self):
        self.sock.close()

    def _timeout(self):
        remaining = self.end - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Codex snapshot deadline exceeded')
        self.sock.settimeout(remaining)

    def _read(self, n):
        out = bytearray()
        while len(out) < n:
            self._timeout()
            data = self.sock.recv(n - len(out))
            if not data:
                raise OSError('Codex connection closed')
            out.extend(data)
        return bytes(out)

    def _handshake(self):
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(('GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n'
                           'Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n'
                           f'Sec-WebSocket-Key: {key}\r\n\r\n').encode())
        headers = bytearray()
        while not headers.endswith(b'\r\n\r\n') and len(headers) < 8192:
            headers.extend(self._read(1))
        lines = headers.decode('ascii').split('\r\n')
        fields = {k.lower(): v.strip() for line in lines[1:] if ':' in line for k, v in [line.split(':', 1)]}
        expected = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if not lines[0].startswith('HTTP/1.1 101 ') or fields.get('sec-websocket-accept') != expected:
            raise ValueError('Invalid Codex WebSocket handshake')

    def _send(self, data, op=1):
        with self.write_lock:
            self._write_frame(data, op)

    def _write_frame(self, data, op):
        self._timeout()
        mask, n = os.urandom(4), len(data)
        if n > MAX_BYTES:
            raise ValueError('Codex request too large')
        head = bytes([0x80 | op])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0xfe]) + struct.pack('>H', n)
        else:
            head += bytes([0xff]) + struct.pack('>Q', n)
        self.sock.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))

    def _message(self):
        parts = bytearray()
        started = False
        for _ in range(128):
            h = self._read(2)
            final, op, n = h[0] & 0x80, h[0] & 15, h[1] & 127
            if h[0] & 0x70 or h[1] & 0x80:
                raise ValueError('Invalid server frame')
            if n >= 126:
                n = struct.unpack('>H' if n == 126 else '>Q', self._read(2 if n == 126 else 8))[0]
            limit = getattr(self, "response_limit", MAX_BYTES)
            if n > limit or len(parts) + n > limit:
                raise ValueError('Codex response too large')
            data = self._read(n)
            if op == 9:
                if not final or n > 125:
                    raise ValueError('Invalid ping')
                self._send(data, 10)
                continue
            if op == 10:
                continue
            if (op == 1 and started) or (op == 0 and not started) or op not in (0, 1):
                raise ValueError('Invalid data frame')
            started = True
            parts.extend(data)
            if final:
                return json.loads(parts)
        raise ValueError('Too many Codex frames')

    def request(self, method, params):
        if method not in ('initialize', 'thread/loaded/list', 'thread/read', 'thread/turns/list',
                          'skills/list', 'permissionProfile/list', 'collaborationMode/list'):
            raise ValueError('Read-only Codex method required')
        return self._request(method, params)

    def start_turn(self, thread_id, inputs, message_id):
        return self._request('turn/start', dict(threadId=thread_id, input=inputs,
                                               clientUserMessageId=message_id))

    def steer_turn(self, thread_id, turn_id, inputs, message_id):
        return self._request('turn/steer', dict(threadId=thread_id, expectedTurnId=turn_id,
                                               input=inputs, clientUserMessageId=message_id))

    def interrupt_turn(self, thread_id, turn_id):
        return self._request('turn/interrupt', dict(threadId=thread_id, turnId=turn_id))

    def respond(self, request_id, result):
        self._send(json.dumps(dict(id=request_id, result=result)).encode())

    def take_events(self):
        events, self.events, self.event_bytes = self.events, [], 0
        return events

    def _buffer(self, obj):
        size = len(json.dumps(obj).encode())
        if len(self.events) >= 128 or self.event_bytes + size > 4 * 1024 * 1024:
            raise ValueError('Codex event buffer full')
        self.events.append(obj)
        self.event_bytes += size

    def _request(self, method, params):
        self.seq += 1
        self._send(json.dumps(dict(id=self.seq, method=method, params=params)).encode())
        for _ in range(64):
            obj = self._message()
            if not isinstance(obj, dict):
                raise ValueError('Invalid Codex RPC object')
            if 'method' in obj:
                self._buffer(obj)
                continue  # 服务端通知/请求的 id 属于另一方向，不当作本次确认。
            if obj.get('id') == self.seq:
                if isinstance(obj.get('error'), dict):
                    raise Rejected('Codex rejected request')
                if not isinstance(obj.get('result'), dict):
                    raise ValueError('Codex RPC failed')
                return obj['result']
        raise ValueError('Too many Codex notifications')


def socket_path():
    return os.environ.get('TOWER_CODEX_SOCKET') or os.path.join(
        os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex'),
        'app-server-control/app-server-control.sock')


def active_turn(client, thread_id):
    """只读最新一轮摘要，不扫描历史；已换轮、已结束或模糊结果都不猜。"""
    result = client.request('thread/turns/list', dict(threadId=thread_id, limit=1,
                                                    itemsView='summary', sortDirection='desc'))
    turns = result.get('data')
    if not isinstance(turns, list) or len(turns) != 1 or not isinstance(turns[0], dict):
        return None
    turn = turns[0]
    tid = turn.get('id')
    return tid if turn.get('status') == 'inProgress' and isinstance(tid, str) and tid.strip() else None


def loaded():
    """完整的有界 loaded 快照；任何错误返回 None，不用半份快照冒充成功。"""
    client = None
    try:
        client = Client(socket_path(), time.monotonic() + TIMEOUT)
        cursor, seen, ids = None, set(), []
        for _ in range(10):
            page = client.request('thread/loaded/list', {'limit': 100, 'cursor': cursor})
            data = page.get('data')
            if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
                raise ValueError('Invalid loaded list')
            ids.extend(x for x in data if x not in ids)
            if len(ids) > MAX_THREADS:
                raise ValueError('Too many loaded threads')
            cursor = page.get('nextCursor')
            if not cursor:
                break
            if not isinstance(cursor, str) or cursor in seen:
                raise ValueError('Invalid loaded cursor')
            seen.add(cursor)
        else:
            raise ValueError('Too many loaded pages')
        out = []
        for sid in ids:
            thread = client.request('thread/read', {'threadId': sid, 'includeTurns': False}).get('thread')
            if not isinstance(thread, dict) or thread.get('id') != sid:
                raise ValueError('Invalid Codex thread metadata')
            out.append(thread)
        return out
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, struct.error):
        return None
    finally:
        if client:
            client.close()
