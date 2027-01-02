"""bridge_helper.py — 访客小软件（二期）接入：一次性配对码、小软件钥匙、/share/_helper/<动作> 接口。
流程：已绑定设备的访客页 POST /share/<token>/bridge/pair 领配对码（2 分钟、一次性）→ 页面用 tower-visitor:// 链接唤起小软件
→ 小软件 claim 换钥匙（只存摘要，落盘，Tower 重启后仍有效、小软件自动重连）→ 访客在小软件里确认后 connect，之后 poll/result 与访客页同一条通道。
小软件请求不带 Cookie/Origin，凭 Authorization: Bearer <钥匙>；每次都重核分享仍可用、会话仍是那一条。"""
import json
import secrets
from urllib.parse import urlsplit
import threading
import time
from hashlib import sha256

from . import bridge_ops, bridge_rules as rules, bridge_store, store
from .bridge import Closed, broker

CODE_TTL, KEY_TTL, MAX_ENTRIES = 120, 24 * 3600, 2000
OS_NAMES = {"windows": "Windows", "macos": "Mac"}
_mu = threading.Lock()
_codes = {}   # 配对码摘要 -> (share_id, 到期)


def _h(v):
    return sha256(v.encode()).hexdigest()


def reset():
    with _mu:
        _codes.clear()
    bridge_store.drop_helper_keys()


def _gc(d, now):
    for k in [k for k, (_, exp) in d.items() if exp < now]:
        del d[k]
    while len(d) > MAX_ENTRIES:
        d.pop(next(iter(d)))


def pair(share_id, now=None):
    """访客页领配对码；同一分享只留最新一枚。-> 配对码"""
    now = now or time.time()
    code = secrets.token_urlsafe(18)
    with _mu:
        _gc(_codes, now)
        for k in [k for k, (sid, _) in _codes.items() if sid == share_id]:
            del _codes[k]
        _codes[_h(code)] = (share_id, now + CODE_TTL)
    return code


def claim(code, now=None):
    """配对码换钥匙；码用过或过期返回 None。-> (share_id, 钥匙)"""
    now = now or time.time()
    if not isinstance(code, str) or not 10 <= len(code) <= 64:
        return None
    with _mu:
        _gc(_codes, now)
        got = _codes.pop(_h(code), None)
        if not got:
            return None
    key = secrets.token_urlsafe(32)
    bridge_store.save_helper_key(_h(key), got[0], now + KEY_TTL)
    return got[0], key


def share_of_key(key, now=None):
    now = now or time.time()
    if not isinstance(key, str) or not 20 <= len(key) <= 100:
        return None
    return bridge_store.helper_key_share(_h(key), now)


def revoke_share(share_id):
    """主人重置设备 / 关开关时，作废该分享所有小软件钥匙和配对码。"""
    with _mu:
        for k in [k for k, (sid, _) in _codes.items() if sid == share_id]:
            del _codes[k]
    bridge_store.drop_helper_keys(share_id)


def _bearer(h):
    v = h.headers.get("Authorization") or ""
    return v[7:].strip() if v.startswith("Bearer ") else ""


def _info(body):
    """小软件上报的系统、开放范围与能力 -> (状态文字, 连接信息)；不合规返回 None。"""
    osn, roots, caps = body.get("os"), body.get("roots"), body.get("caps")
    if osn not in OS_NAMES or not isinstance(roots, list) or not isinstance(caps, list) or len(roots) > 20:
        return None
    roots = [rules.label(r, 100) for r in roots if isinstance(r, str) and r.strip()]
    caps = [c for c in bridge_ops.CAPS if c in caps]
    full = body.get("full") is True
    if not (roots or full) and "files" in caps:
        return None
    where = "整台电脑" if full else (f"{len(roots)} 个文件夹" if len(roots) > 1 else (roots[0] if roots else "不开放文件"))
    return (f"小软件 · {OS_NAMES[osn]} · {where}",
            {"kind": "helper", "os": osn, "roots": roots, "full": full, "caps": caps})


def handle(h, act, raw, *, usable_share, ip_bad):
    """POST /share/_helper/<act> -> (状态码, 字典)。usable_share(share_id) 返回仍可用的分享或 None；ip_bad() 记一次失败。"""
    try:
        body = json.loads(raw) if raw else {}
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "请求无效"}
    if act == "claim":
        got = claim(body.get("code"))
        share = usable_share(got[0]) if got else None
        if not share:
            ip_bad()
            return 403, {"ok": False, "error": "配对码无效或已过期，请回到分享页重新点「用小软件连接」"}
        return 200, {"ok": True, "key": got[1], "title": rules.label(share.get("title") or "Tower 会话", 120)}
    sid = share_of_key(_bearer(h))
    if not sid:
        ip_bad()
        return 401, {"ok": False, "error": "小软件未配对或配对已失效"}
    share = usable_share(sid)
    if not share:
        broker.disconnect(sid)
        return 410, {"ok": False, "error": "分享已失效或管理员关闭了连接"}
    conn = body.get("conn")
    if act == "connect":
        got = _info(body)
        if not got:
            return 400, {"ok": False, "error": "开放范围或能力无效"}
        cid = broker.connect(sid, got[0], got[1])
        bridge_store.add_bridge_log(sid, "connect", got[0], True)
        return 200, {"ok": True, "conn": cid}
    if act == "poll":
        try:
            return 200, {"ok": True, "job": broker.poll(sid, conn)}
        except Closed as e:
            if broker.status(sid) is None:  # 没有任何连接（Tower 重启过或连接闲置被清）：钥匙仍有效，让小软件重新 connect
                return 409, {"ok": False, "error": str(e), "reconnect": True}
            return 410, {"ok": False, "error": str(e)}  # 被别的连接顶掉（例如访客改用网页连接）
    if act == "result":
        return 200, {"ok": broker.result(sid, conn, body.get("id"), body.get("payload"))}
    if act == "disconnect":
        if isinstance(conn, str) and broker.disconnect(sid, conn):
            bridge_store.add_bridge_log(sid, "disconnect", "访客断开小软件", True)
        if body.get("revoke") is True:
            bridge_store.drop_helper_key(_h(_bearer(h)))
        return 200, {"ok": True}
    return 404, {"ok": False, "error": "not found"}


def alive_share(share_id, find_pane):
    """分享仍可用且会话仍是当初那一条 -> 分享字典或 None。"""
    from .bridge_api import usable
    share = store.get_by_id(share_id)
    if not usable(share):
        return None
    pane = find_pane(share["pane_id"])
    if not pane or store.pane_identity(pane) != share["session_identity"]:
        return None
    return share


def post(h, ip, find_pane, *, host_ok, locked, fail, reply):
    """sandbox_http 转交的 POST /share/_helper/<act>；路径在日志里脱敏成 /share/_helper。"""
    from .guest_body import read_bridge
    act, now = urlsplit(h.path).path[15:], time.time()
    h.path = "/share/_helper"
    if not host_ok or locked(ip, now):
        return reply(h, 404, {"ok": False, "error": "not found"})
    alive = lambda sid: alive_share(sid, lambda pid: find_pane(pid, act == "poll"))  # noqa: E731
    return reply(h, *handle(h, act, read_bridge(h, act), usable_share=alive, ip_bad=lambda: fail(ip, now)))
