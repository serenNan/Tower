"""api.py — 主人端分享管理接口的业务层（路由在 mirror_routes_s，Host/Origin/CSRF 由主站入口先防护）。
每个函数返回 (HTTP 状态码, 字典)。找 pane 用调用方传的 find_pane(pane_id)，投递用调用方传的 deliver(pane, text, rid, expected)
-> (code, msg)；本包不碰 mirror_send_receipts。"""
import json
import re

from . import bridge_api, guest_status, public_url, store, switch
from .bridge import broker

PANE_RE = re.compile(r"^[A-Za-z0-9:_.\-]{1,64}$")
CREATE_KEYS = {"pane", "title", "mode", "exec_policy", "show_tools", "mask_sensitive", "expires_hours", "access", "style"}
UPDATE_KEYS = {"id", "mode", "exec_policy", "show_tools", "mask_sensitive", "paused", "access", "style", "expires_hours"}
NEW_POLICIES = ("approve", "direct")  # 三种权限：只读 / 审批后发送(approve) / 直接发送(direct)；旧库的 sandbox 只读兼容，不再新建


def _bool(v):
    return isinstance(v, bool)


def public_view(share):
    """去掉 token_hash、加密链接和明文 token，布尔字段还原成 bool。"""
    out = {k: v for k, v in share.items() if k not in ("token_hash", "device_hash", "token_enc", "token", "past", "swap", "swap_note")}
    out.setdefault("device_bound", bool(share.get("device_hash")))
    for k in ("show_tools", "mask_sensitive", "revoked", "paused", "sandboxed", "bridge"):
        out[k] = bool(out[k])
    out["style"] = guest_status.style_of(share)
    return out


def _err(code, msg):
    return code, {"ok": False, "error": msg}


def _validate(body, keys, *, create):
    """字段白名单 + 类型/范围校验；通过返回 None，否则 (code, dict)。"""
    if not isinstance(body, dict) or set(body) - keys:
        return _err(400, "请求字段无效")
    checks = {"mode": lambda v: v in store.MODES, "exec_policy": lambda v: v in NEW_POLICIES,
              "show_tools": _bool, "mask_sensitive": _bool, "paused": _bool,
              "expires_hours": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 24 * 365,
              "title": lambda v: isinstance(v, str) and len(v) <= 80, "access": lambda v: v in store.ACCESS, "style": lambda v: v in guest_status.STYLES}
    bad = [k for k, v in body.items() if k in checks and not checks[k](v)]
    return _err(400, f"字段取值无效: {', '.join(bad)}") if bad else None


def list_shares(pane_id):
    if not isinstance(pane_id, str) or not PANE_RE.match(pane_id):
        return _err(400, "pane 无效")
    st = public_url.status()
    def link(tok):  # 主人随时可再复制；旧分享没存链接就是空串
        return "" if not tok else public_url.share_url(st["base_url"], tok) if st["base_url"] else "/share/" + tok
    rows = store.list_for_pane(pane_id)
    for s in rows:
        if s.get("expired") and s.get("access") == "session":  # 过期的单开沙箱会话：关会话、收掉分享
            store.revoke_share(s["id"])
            _close_sandbox(s)
    rows = [s for s in rows if not (s.get("expired") and s.get("access") == "session")]
    from .guard import state as guard_state

    def blocks(s):
        return guard_state.recent_blocks(str(s.get("session_identity", "")).split(":", 1)[-1]) if s.get("access", "full") != "full" else []
    shares = [{**public_view(s), "link": link(s.get("token")), "bridge_info": bridge_api.owner_view(s), "guard_blocks": blocks(s), "swap": switch.owner_view(s)} for s in rows]
    held = {s["id"] for s in rows if switch.busy(s)}
    queue = [q for q in store.list_queue(pane_id=pane_id) if not (q["auto"] and q["share_id"] in held)]  # 换工具时替客户收着的，会自动送
    titles = {s["id"]: s["title"] for s in shares}
    return 200, {"ok": True, "public": st, "shares": shares,
                 "queue": [{**q, "share_title": titles.get(q["share_id"], "")} for q in queue], "moved": None if rows else switch.moved_to(pane_id)}


def create(body, *, find_pane):
    bad = _validate(body, CREATE_KEYS, create=True)
    if bad:
        return bad
    pane_id = body.get("pane")
    if not isinstance(pane_id, str) or not PANE_RE.match(pane_id):
        return _err(400, "pane 无效")
    mode, policy = body.get("mode", "readonly"), body.get("exec_policy", "approve")
    pane = find_pane(pane_id)
    if not pane or not pane.get("sid"):
        return _err(404, "找不到这个会话，或它还没有会话 ID")
    title = (body.get("title") or pane.get("title") or pane.get("name") or pane_id)[:80]
    ok = sandboxable(pane)
    access = body.get("access") or ("turn" if ok and not sandbox_not_ready(pane) else "full")  # 没指定时：守卫就绪的会话默认沙箱
    if access != "full" and not ok:
        return _err(400, "这类会话还不支持沙箱")
    if access != "full":
        why = sandbox_not_ready(pane) if access == "turn" else sandbox_not_ready(agent=pane.get("agent") or "")
        if why:
            return _err(409, why)
    target, origin_pane = pane, ""  # 单开沙箱会话：分享绑新会话，origin_pane 记从哪个会话开出来的（主人在原会话也能看到它）
    if access == "session":
        from .guard import session as sandbox_session
        got = sandbox_session.spawn(pane, title, find_pane=find_pane)
        if isinstance(got, str):
            return _err(502, got)
        target, origin_pane = got, pane.get("id") or pane_id
    try:
        share, token = store.create_share(
            target.get("id") or pane_id, store.pane_identity(target), title, mode, policy,
            show_tools=body.get("show_tools", False), mask_sensitive=body.get("mask_sensitive", True), expires_hours=body.get("expires_hours", 24),
            access=access, origin_pane=origin_pane, style=body.get("style") or ("" if "show_tools" in body else "chat"))
    except store.BridgeConflict as e:
        return _err(409, str(e))
    st = public_url.status()
    url = public_url.share_url(st["base_url"], token) if st["base_url"] else ""
    return 201, {"ok": True, "share": public_view(share), "token": token, "url": url, "public_status": st}


SANDBOX_AGENTS = ("claude", "pi", "opencode", "agy", "codex")


def sandboxable(pane):
    return (pane.get("agent") or "") in SANDBOX_AGENTS


def sandbox_not_ready(pane=None, sid="", agent=""):
    """-> None 或中文原因：守卫装好了，且（原会话按轮次时）这个会话是在守卫装好之后启动的。"""
    from .guard import install
    sid, agent = sid or (pane or {}).get("sid") or "", (pane or {}).get("agent") or agent or ""
    if not agent:
        return "未知会话类型，暂不支持沙箱"
    return install.share_block(sid, agent) if (pane is not None or sid) else install.ready(agent)


def deliver_block(share):
    from .guard import install
    return install.deliver_block(share)


def _renew(share, body, find_pane=None):
    if set(body) != {"id", "expires_hours"}:
        return _err(400, "改期限要单独提交")
    if not share or share["revoked"]:
        return _err(404, "分享不存在或已撤销")
    pane, ident = find_pane(share["pane_id"]) if find_pane else None, share["session_identity"]
    if find_pane and not (pane and (store.pane_identity(pane) == ident or ident.endswith(":"))):
        return _err(409, "找不到这条分享对应的会话，可能已关闭或换过；请稍后再试，仍不行就新建分享")
    try:
        updated = store.renew(share["id"], body["expires_hours"])
    except store.BridgeConflict as e:
        return _err(409, str(e))
    if not updated:
        return _err(409, "单开沙箱的分享过期后会话已关闭，不能恢复，请新建分享")
    return 200, {"ok": True, "share": public_view(updated)}


def update(body, *, find_pane=None):
    bad = _validate(body, UPDATE_KEYS, create=False)
    if bad:
        return bad
    share = store.get_by_id(body.get("id")) if isinstance(body.get("id"), str) else None
    if "expires_hours" in body:
        return _renew(share, body, find_pane)
    if not store.is_active(share):
        return _err(404, "分享不存在或已失效")
    if "access" in body and (body["access"] == "session") != (share.get("access") == "session"):
        return _err(400, "单开沙箱会话只能在新建分享时选，不能和其他访问范围互换")
    agent, _, sid = str(share.get("session_identity", "")).partition(":")
    if body.get("access", "full") != "full" and (agent or "claude") not in SANDBOX_AGENTS:
        return _err(400, "这类会话还不支持沙箱")
    if body.get("access") == "turn" and share.get("access") != "turn":
        why = sandbox_not_ready(sid=sid, agent=agent)
        if why:
            return _err(409, why)
    fields = {k: v for k, v in body.items() if k != "id"}
    updated = store.update_share(share["id"], **fields)
    if not bridge_api.usable(updated):  # 改成只读或暂停：访客电脑立即断开
        broker.disconnect(share["id"])
    return 200, {"ok": True, "share": public_view(updated)}


def revoke(body):
    if not (isinstance(body, dict) and set(body) == {"id"} and isinstance(body["id"], str)):
        return _err(400, "请求字段无效")
    share = store.get_by_id(body["id"])
    if not store.revoke_share(body["id"]):
        return _err(404, "分享不存在")
    broker.disconnect(body["id"])
    _close_sandbox(share)
    return 200, {"ok": True}


def _close_sandbox(share):
    if share and share.get("access") == "session":
        from .guard import session as sandbox_session
        sandbox_session.close(share)


bridge_action = bridge_api.owner_action  # 连接访客电脑：开 / 关 / 断开 / 重置设备


def approve(body, *, deliver, find_pane):
    """同意/拒绝一条待审批访客消息；同意时重核分享有效、会话身份未变，再投递。"""
    if not (isinstance(body, dict) and set(body) == {"queue_id", "action"} and isinstance(body["queue_id"], str)
            and body["action"] in ("approve", "reject")):
        return _err(400, "请求字段无效")
    item = store.get_queue(body["queue_id"])
    if not item or item["status"] != "pending":
        return _err(409, "这条消息不存在或已处理")
    if body["action"] == "reject":
        store.decide_queue(item["id"], "rejected")
        return 200, {"ok": True, "status": "rejected"}
    if not item["send_id"]:
        return _err(409, "上次投递没确认成功，不能重发；请到 Mac 上核对，确实没送到就拒绝这条、让访客重发")
    share = store.get_by_id(item["share_id"])
    if not store.is_active(share):
        store.decide_queue(item["id"], "rejected")
        return _err(410, "分享已撤销或过期，消息已作废")
    if switch.busy(share):
        return _err(409, "正在换工具，换好再同意；现在送进去新会话看不到")
    pane = find_pane(share["pane_id"])
    if not pane or store.pane_identity(pane) != share["session_identity"]:
        return _err(409, "会话已变化或已关闭，未投递")
    why = deliver_block(share)
    if why:
        return _err(409, why + "，未投递")
    if store.decide_queue(item["id"], "approved", send_id=item["send_id"]) is None:
        return _err(409, "这条消息已被处理")
    code, msg = deliver(pane, bridge_api.with_hint(share["id"], store.guest_prefix(share) + item["text"]), item["send_id"], share["session_identity"])[:2]
    if code != 202:
        from tower_app.features.web.chat import mirror_send
        # 只有明确没送到才能再投；结果不明、或原文还留在终端输入框里的锁住，免得同一条进会话两遍
        store.reopen_queue(item["id"], lock=code >= 500 or msg in (mirror_send.LEFT_MULTILINE, mirror_send.LEFT_IN_BOX))
        return _err(502 if code >= 500 else code, f"投递失败：{msg}")
    broker.hinted(share["id"])
    return 200, {"ok": True, "status": "approved"}


def _bad_chat_text(text):
    if not isinstance(text, str):
        return True
    if any((ord(c) < 0x20 and c not in "\n\t") or ord(c) == 0x7F or 0x80 <= ord(c) <= 0x9F for c in text):
        return True
    s = text.strip()
    return not (1 <= len(s) <= store.CHAT_MAX_LEN)


def chat_list(pane_id, share_id="", after_id=0):
    """管理员侧拉取当前会话活跃分享的私聊：有活跃分享才展示私聊入口。"""
    if not isinstance(pane_id, str) or not PANE_RE.match(pane_id):
        return _err(400, "pane 无效")
    active = [public_view(s) for s in store.list_for_pane(pane_id) if store.is_active(s)]
    last_map = store.chat_last_ids([s["id"] for s in active])
    items = [{"id": s["id"], "title": s["title"], "mode": s["mode"], "exec_policy": s["exec_policy"],
              "last_id": last_map.get(s["id"], 0)} for s in active]
    chosen = share_id if any(x["id"] == share_id for x in items) else (items[0]["id"] if items else "")
    try:
        aid = max(0, int(after_id or 0))
    except (TypeError, ValueError):
        aid = 0
    msgs = store.list_chat(chosen, after_id=aid) if chosen else []
    last_id = msgs[-1]["id"] if msgs else max(aid, last_map.get(chosen, 0))
    return 200, {"ok": True, "shares": items, "share_id": chosen, "messages": msgs, "last_id": last_id}


def chat_send(body):
    """管理员给某条活跃分享的访客发私聊消息。"""
    if not (isinstance(body, dict) and set(body) == {"share_id", "text"} and isinstance(body["share_id"], str)):
        return _err(400, "请求字段无效")
    if _bad_chat_text(body["text"]):
        return _err(400, f"消息需 1-{store.CHAT_MAX_LEN} 字，且不含非法控制字符")
    share = store.get_by_id(body["share_id"])
    if not store.is_active(share):
        return _err(404, "分享不存在或已失效")
    msg = store.add_chat(share["id"], "owner", body["text"])
    return 201, {"ok": True, "message": msg}


def guest_chat_list(share, after_id=0):
    try:
        aid = max(0, int(after_id or 0))
    except (TypeError, ValueError):
        aid = 0
    msgs = store.list_chat(share["id"], after_id=aid)
    last_id = msgs[-1]["id"] if msgs else max(aid, store.chat_last_ids([share["id"]]).get(share["id"], 0))
    return 200, {"ok": True, "share_id": share["id"], "messages": msgs, "last_id": last_id}


def guest_chat_send(share, body):
    if not (isinstance(body, dict) and set(body) == {"text"} and not _bad_chat_text(body.get("text"))):
        return _err(400, f"消息需 1-{store.CHAT_MAX_LEN} 字，且不含非法控制字符")
    return 201, {"ok": True, "message": store.add_chat(share["id"], "guest", body["text"])}


def guest_chat_post(share, is_img, raw, text=""):
    if is_img:
        return chat_send_img(share["id"], "guest", raw, text)
    try:
        body = json.loads(raw) if raw else None
    except ValueError:
        body = None
    return guest_chat_send(share, body)


def chat_send_img(share_id, sender, data, text=""):
    """管理员或访客在私聊里发图片（可附带文字）：校验分享有效与图片魔数，落盘并生成一条消息。"""
    share = store.get_by_id(share_id) if isinstance(share_id, str) else None
    if not store.is_active(share):
        return _err(404, "分享不存在或已失效")
    if text and _bad_chat_text(text):
        return _err(400, f"文字需 1-{store.CHAT_MAX_LEN} 字，且不含非法控制字符")
    name = store.save_chat_img(share["id"], data)
    if not name:
        return _err(400, "仅支持 10MB 以内的 PNG/JPG/WEBP/GIF 图片")
    return 201, {"ok": True, "message": store.add_chat(share["id"], sender, text or "", img=name)}


def chat_read_img(share_id, name):
    """读取某条分享的私聊图片 -> (200, bytes, mime) 或 (404, b'', 'text/plain')。"""
    got = store.read_chat_img(share_id, name) if isinstance(share_id, str) else None
    return (200, got[0], got[1]) if got else (404, b"not found", "text/plain; charset=utf-8")
