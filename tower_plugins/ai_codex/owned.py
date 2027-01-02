"""Tower 新建轮的连接所有权和审批；普通 threading，不接管原 App 的旧请求。"""
import atexit
import copy
import hashlib
import json
import select
import threading
import time
from collections import OrderedDict

import tower_plugins.ai_codex.approval as approval

LIMIT, MAX_PENDING, MAX_SECONDS = 32, 32, 24 * 3600
_LOCK, _OWNED, _ISSUES = threading.RLock(), {}, OrderedDict()
_REV = 0


def _changed():
    global _REV
    _REV += 1


def _issue(pid, message):
    _ISSUES[pid] = message
    while len(_ISSUES) > 128:
        _ISSUES.popitem(last=False)


class Owned:
    def __init__(self, pane, client, turn):
        self.pid, self.sid, self.turn = pane["id"], pane["sid"], turn
        self.client, self.pending = client, OrderedDict()
        self.received = OrderedDict()
        self.closed, self.started = threading.Event(), time.monotonic()
        self.thread = threading.Thread(target=self.run, daemon=True, name="codex-owned-turn")

    def finish(self, reason=""):
        with _LOCK:
            self.closed.set()
            self.pending.clear()
            self.client.close()
            if _OWNED.get(self.pid) is self:
                _OWNED.pop(self.pid)
                if reason:
                    _issue(self.pid, reason)
                _changed()

    def event(self, obj):
        params = obj.get("params")
        if not isinstance(params, dict) or params.get("threadId") != self.sid:
            return
        method = obj.get("method")
        with _LOCK:
            if self.closed.is_set() or _OWNED.get(self.pid) is not self:
                return
            if method == "serverRequest/resolved":
                rid = params.get("requestId")
                self.pending = OrderedDict((t, p) for t, p in self.pending.items() if p["request_id"] != rid)
                _changed()
                return
            full_turn = params.get("turn")
            turn = params.get("turnId") or (full_turn.get("id") if isinstance(full_turn, dict) else None)
            if turn != self.turn:
                return
            if method == "turn/completed":
                self.finish()
            elif "id" in obj:
                fingerprint = hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()
                if fingerprint in self.received:
                    return
                self.received[fingerprint] = True
                if len(self.received) > 128:
                    self.received.popitem(last=False)
                if method == "item/tool/call":
                    return self.unsupported_tool(obj)
                if len(self.pending) >= MAX_PENDING:
                    raise ValueError("审批过多，请回 Codex 处理")
                request = approval.prepare(obj, self.sid, self.turn)
                self.pending[request["token"]] = request
                _changed()

    def unsupported_tool(self, obj):
        rid, params = obj["id"], obj["params"]
        if (isinstance(rid, bool) or not isinstance(rid, (str, int)) or len(str(rid)) > 256 or
                not isinstance(params.get("callId"), str) or not isinstance(params.get("tool"), str)):
            raise ValueError("动态工具请求不可识别")
        message = "动态工具不受支持，需原 Codex 宿主；Tower 未执行此工具。"
        self.client.end = time.monotonic() + 5
        self.client.respond(rid, dict(success=False, contentItems=[dict(type="inputText", text=message)]))
        _issue(self.pid, message)
        _changed()

    def run(self):
        try:
            for event in self.client.take_events():
                self.event(event)
            while not self.closed.is_set():
                if time.monotonic() - self.started > MAX_SECONDS:
                    raise ValueError("控制连接已过期，请回 Codex 处理")
                if not select.select([self.client.sock], [], [], 0.5)[0]:
                    continue
                self.client.end = time.monotonic() + 5
                event = self.client._message()
                if not isinstance(event, dict):
                    raise ValueError("控制消息不可识别")
                self.event(event)
        except (OSError, ValueError, TypeError, KeyError):
            self.finish("审批控制连接已断开或请求不受支持，请到 Codex 检查；Tower 不会自动批准或执行工具。")
        finally:
            self.finish()


def adopt(pane, client, turn):
    with _LOCK:
        old = _OWNED.get(pane["id"])
        if len(_OWNED) >= LIMIT and not old:
            return False
        owner = Owned(pane, client, turn)
        _OWNED[pane["id"]] = owner
        _ISSUES.pop(pane["id"], None)
        _changed()
    if old:
        old.finish()
    try:
        owner.thread.start()
    except RuntimeError:
        owner.finish("无法建立审批控制连接，请到 Codex 检查")
        return False
    client.owned_handoff = True
    return True


def snapshot(pane):
    with _LOCK:
        owner = _OWNED.get(pane["id"])
        if owner and owner.pending:
            return copy.deepcopy(next(iter(owner.pending.values()))["card"])
        message = _ISSUES.get(pane["id"])
    if message or (pane.get("status") == "等确认" and not owner):
        return dict(q="", opts=[], msg=message or "Tower 未持有这轮有效审批连接，请在原 Codex 客户端查看并处理。", source="codex")
    return None


def choose(pane, body):
    if not isinstance(body, dict) or not isinstance(body.get("approval_token"), str):
        return 403, "这轮审批不由 Tower 持有，请在 Codex 中处理"
    with _LOCK:
        owner = _OWNED.get(pane["id"])
        if not owner or owner.sid != pane.get("sid") or owner.closed.is_set():
            return 409, "审批连接已失效，请刷新并到 Codex 检查"
        token = body["approval_token"]
        pending = owner.pending.get(token)
        if not pending:
            return 409, "审批已解决、过期或不属于当前轮，请刷新"
        try:
            result = approval.answer(pending, body)
        except ValueError as error:
            return 400, str(error)
        owner.pending.pop(token)
        _changed()
        try:
            owner.client.end = time.monotonic() + 5
            owner.client.respond(pending["request_id"], result)
        except (OSError, ValueError, TypeError):
            owner.finish("审批响应结果未知，请到 Codex 检查；不会自动重发。")
            return 504, "审批响应结果未知，请到 Codex 检查；不会自动重发。"
        return 202, "已发送选择，等待 Codex 确认"


def stamp():
    with _LOCK:
        return str(_REV)


def shutdown():
    with _LOCK:
        owners = list(_OWNED.values())
    for owner in owners:
        owner.finish()
    for owner in owners:
        owner.thread.join(timeout=1)
    with _LOCK:
        _ISSUES.clear()


atexit.register(shutdown)
