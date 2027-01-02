"""CLI公开正文/工具输入输出的按需分页；源只读、先遮码再切页。"""
import base64
import hashlib
import hmac
import json
import re
import secrets

import tower_app.features.sessions.ai as ai
import tower_app.features.web.core.step_rows as agy_parse
import tower_app.features.web.chat.mirror_source as source
import tower_app.features.web.chat.mirror_tools as mirror_tools
from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.core.mirror_transcript import transcript_path
from tower_app.features.web.chat.mirror_transcript_parse import _parse

PAGE_BYTES = 64 * 1024
_PUBLIC = {"Bash", "Grep", "Glob", "WebFetch", "WebSearch", "EnterWorktree", "ExitWorktree"}
_KEY = secrets.token_bytes(32)
_REF = re.compile(r"[A-Za-z0-9_.:-]{1,200}\Z")


def public_tool(name):
    return name in _PUBLIC


def _encode(scope, offset):
    raw = json.dumps([scope, offset], separators=(",", ":")).encode()
    signature = hmac.new(_KEY, raw, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(signature + raw).decode().rstrip("=")


def _decode(cursor, scope):
    if not isinstance(cursor, str) or len(cursor) > 1500:
        raise ValueError("invalid cursor")
    raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
    signature, data = raw[:32], raw[32:]
    if not hmac.compare_digest(signature, hmac.new(_KEY, data, hashlib.sha256).digest()):
        raise ValueError("invalid cursor")
    saved, offset = json.loads(data)
    if saved[:4] != scope[:4] or type(offset) is not int or offset < 0:
        raise ValueError("invalid cursor")
    if saved[4] != scope[4]:
        raise RuntimeError("source changed")
    return offset


def _text(path, idx, kind, ref):
    if kind == "text":
        offset = idx["text"].get(ref)
        if offset is None:
            return None
        msgs = _parse([source.read(path, offset)], tools=False)
        return next((m[2] for m in msgs if source.item_id(m) == ref), None)
    call = idx["calls"].get(ref)
    if not call or not public_tool(call[1]):
        return None
    o = json.loads(source.read(path, call[0]))
    if agy_parse.is_record(o):
        mid = f"agy-{o['step_index']}"
        calls = [tc for tc in o.get("tool_calls") or [] if isinstance(tc, dict)] if isinstance(o.get("tool_calls"), list) else []
        blocks = [agy_parse._tool_use(tc, mid, n) for n, tc in enumerate(calls)]
    else:
        blocks = o["message"]["content"]
    block = next(b for b in blocks if isinstance(b, dict) and b.get("id") == ref)
    if kind == "input":
        return json.dumps(block.get("input") or {}, ensure_ascii=False, indent=2)
    offset = idx["results"].get(ref)
    if offset is None:
        return None
    o = json.loads(source.read(path, offset))
    if agy_parse.is_record(o):
        return agy_parse._result_text(o.get("content"))
    block = next(b for b in o["message"]["content"] if isinstance(b, dict) and b.get("tool_use_id") == ref)
    return mirror_tools._text(block, o.get("toolUseResult"))


def get(pane, kind, ref, cursor=None):
    if not pane:
        return 404, {"error": "找不到会话"}
    if kind not in ("text", "input", "output") or not isinstance(ref, str) or not _REF.fullmatch(ref):
        return 400, {"error": "内容参数无效"}
    path = transcript_path(pane)
    if not path or ai.can(pane, "chain") or ai.owner(path):
        return 404, {"error": "来源未提供此公开内容"}
    try:
        rev, idx = source.index(path)
        scope = [pane["id"], pane.get("sid"), kind, ref, rev]
        start = _decode(cursor, scope) if cursor else 0
        text = _text(path, idx, kind, ref)
        if text is None:
            return 404, {"error": "来源未提供此公开内容"}
        text = display(text)
        if start > len(text):
            raise ValueError("invalid cursor")
        part = text[start:].encode("utf-8")[:PAGE_BYTES].decode("utf-8", "ignore")
        end = start + len(part)
        if source.revision(path) != rev:
            raise RuntimeError("source changed")
        return 200, {"text": part, "next": _encode(scope, end) if end < len(text) else None,
                     "eof": end >= len(text), "masked": False, "revision": rev}
    except (RuntimeError, ValueError) as err:
        return (409 if str(err) == "source changed" else 400), {"error": "源记录已变化，请重新打开" if str(err) == "source changed" else "内容游标无效"}
    except (OSError, TypeError, KeyError, StopIteration):
        return 404, {"error": "来源未提供此公开内容"}
