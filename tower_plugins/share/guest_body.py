"""guest_body.py — 访客 POST 请求体的读取与校验：发进会话的文字、访客电脑连接的 JSON。"""
import json

from .bridge_api import MAX_RESULT

MAX_BODY, MAX_TEXT = 16384, 4000


def _ctrl(c):
    """除换行/制表外的控制字符（含 ESC / Ctrl-C / Ctrl-D / DEL / C1 的 CSI）一律不许进终端。"""
    o = ord(c)
    return (o < 0x20 and c not in "\n\t") or o == 0x7F or 0x80 <= o <= 0x9F


def read_text(h):
    try:
        n = int(h.headers.get("Content-Length") or 0)
        body = json.loads(h.rfile.read(n)) if 0 < n <= MAX_BODY else None
    except (ValueError, OSError):
        return None
    if not (isinstance(body, dict) and set(body) == {"text"} and isinstance(body["text"], str)):
        return None
    raw = body["text"]
    if any(_ctrl(c) for c in raw):
        return None
    text = raw.strip()
    return text if 1 <= len(text) <= MAX_TEXT and text[0] not in "!/！／" else None


def read_bridge(h, act):
    """连接接口的原始 body；只有回传结果允许到 MAX_RESULT，超限当空处理。"""
    try:
        n = int(h.headers.get("Content-Length") or 0)
        return h.rfile.read(n) if 0 < n <= (MAX_RESULT if act == "result" else MAX_BODY) else b""
    except (ValueError, OSError):
        return b""
