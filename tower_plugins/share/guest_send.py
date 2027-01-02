"""guest_send.py — 访客往会话里送东西：一句话（换工具时先收下、要审批的入队、其余直接投递）和上传文件的大小、频率限制。
权限闸门在 sandbox_http._check_post，走到这里的都已放行。"""
import re
import secrets
import threading
import time
from collections import deque
from urllib.parse import quote

from . import bridge_api, held as waiting, sandbox_proxy, store
from .bridge import broker
from .guest_body import MAX_TEXT, read_text
from .guest_reply import reply as _send

UPLOAD_MAX, UPLOADS_PER, UPLOAD_WINDOW = 50 << 20, 30, 600  # 访客单次文件上限 / 每个分享 10 分钟内最多次数：别让外人把主人磁盘写满
MAX_KEYS = 1000
TEXT = "text/plain; charset=utf-8"
ASLEEP = "会话正在休眠，需要管理员先唤醒，这条没有发出"
QUEUED = [("X-Share-Queued", "1"), ("X-Send-State", "delivered")]
_SID = re.compile(r"^[A-Za-z0-9_-]{12,80}$")
_uploads, _mu = {}, threading.Lock()


def reset_limits():
    with _mu:
        _uploads.clear()


def _upload_ok(share_id, now):
    with _mu:
        q = _uploads.setdefault(share_id, deque())
        while q and now - q[0] > UPLOAD_WINDOW:
            q.popleft()
        if len(q) >= UPLOADS_PER:
            return False
        q.append(now)
        while len(_uploads) > MAX_KEYS:
            _uploads.pop(next(iter(_uploads)))
        return True


def upload_refused(h, share_id):
    """这次上传收不收 -> None 或 (状态码, 说明)。"""
    try:
        n = int(h.headers.get("Content-Length") or 0)
    except ValueError:
        n = 0
    if not 0 < n <= UPLOAD_MAX:
        return 413 if n > 0 else 400, "文件太大（单个不超过 50MB）" if n else "文件为空"
    return None if _upload_ok(share_id, time.time()) else (429, "上传太频繁，请稍后再试")


def text(h, share, pane, deliver, find_pane):
    """访客发一句话：换工具时先收下，要审批的入队，其余直接投递。"""
    said = read_text(h)
    if said is None:
        return _send(h, 400, f"消息需 1-{MAX_TEXT} 字，不能以 ! 或 / 开头，也不能含控制字符", TEXT)
    if held := waiting.hold(share, said, deliver, find_pane):
        return _send(h, held[0], held[1], TEXT, extra=QUEUED if held[0] == 202 else ())
    if share["exec_policy"] == "approve":
        if store.enqueue_message(share["id"], said) is None:
            return _send(h, 429, "待审批消息已达上限，请等待管理员处理", TEXT)
        return _send(h, 202, "已提交，等待管理员审批通过后送达", TEXT, extra=QUEUED)
    from tower_app.features.sessions import session_wake
    if session_wake.would_stray(pane["id"]):
        return _send(h, 409, ASLEEP, TEXT)
    rid = h.headers.get("X-Send-Id") or ""
    full = bridge_api.with_hint(share["id"], store.guest_prefix(share) + said)
    res = deliver(pane, full, rid if _SID.match(rid) else "sh" + secrets.token_hex(10), share["session_identity"])
    code, extra = res[0], list(res[2]) if len(res) > 2 else []
    if code != 202:
        msg = ASLEEP if session_wake.strayed(res[1]) else res[1] if code == 409 and isinstance(res[1], str) else "会话暂时无法接收消息，请稍后重试"
        return _send(h, 409 if code == 409 else 502, msg, TEXT, extra=[e for e in extra if e[0] in sandbox_proxy.PASS_HEADERS])
    broker.hinted(share["id"])
    import tower_app.features.web.core.mirror_mask as mirror_mask
    return _send(h, 202, res[1] if isinstance(res[1], str) else "已发送", TEXT,
                 extra=[e for e in extra if e[0] in sandbox_proxy.PASS_HEADERS] + [("X-Raw", quote(mirror_mask.raw_key(full.strip())))])
