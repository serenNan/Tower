"""sandbox_http.py — 访客请求的硬隔离入口：完整原生单会话代理壳。mirror_server 在 Host 校验后、tunnel_auth.gate 之前把 /share/... 整个交给这里。
路由只有：GET /share/<token>（原生会话页，sess.page(guest=True) + 外壳注入 + 首份已净化的对话）、/_a/<哈希>.css|js（拆出来的大块样式脚本，见 guest_assets）、GET /share/<token>/s/<子路径> 与 /i/<图>（当前会话的只读接口代理，见 sandbox_proxy）、
POST /share/<token>/s/<动作>（按 readonly / approve / direct 三档放行）、GET /share/<token>/f|v|session-file/…（讲解页抽屉 iframe 与交付件，只放本会话出现过的地址）；老路径 /m、/send 等价于 /s/m、/s/send。其余一律 404，绝不落入主站逻辑。
所有响应由本模块自己写（不经 Handler.reply，不会带上番茄钟/Bark/重载脚本）。token 不进日志/timing：进来第一步就把 handler.path 改成 /share/<redacted>…。
投递由调用方传 deliver(pane, text, rid, expected) -> (code, msg[, extra headers])；找会话用 sess（默认懒加载 mirror_sessions，测试可注入）。"""
import hmac
import json
import re
import secrets
import threading
import time
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import tower_app.features.web.core.mirror_hosts as mirror_hosts
import tower_app.features.web.core.mirror_tunnel_auth as tunnel_auth
from tower_app.features.web.core import fail_log

from . import api as share_api, bridge_api, bridge_helper, guest_assets, guest_page, guest_send, guest_status, guest_theme, held, helper_download, sandbox_proxy, store, switch
from .bridge import broker
from .guest_body import MAX_BODY, read_bridge
from .guest_reply import reply as _send, reply_json as _json

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,80}$")
ROUTE = re.compile(r"^/share/([^/]+)(/.*)?$")
ALIAS = {"/m": "/s/m", "/send": "/s/send"}
FAILS, WINDOW, LOCK, MAX_KEYS = 5, 60, 60, 1000
TOUCH_EVERY = 30
_fails, _locked, _mu = {}, {}, threading.Lock()


def reset_limits():
    with _mu:
        _fails.clear()
        _locked.clear()
    guest_send.reset_limits()


def _ip(h):
    """访客 IP：只有公网（隧道）请求才采信 Cf-Connecting-Ip / X-Forwarded-For；内网直连取连接地址，防伪造头绕锁。"""
    hd = h.headers
    if tunnel_auth.is_public_request(hd):
        xff = [p.strip() for p in (hd.get("X-Forwarded-For") or "").split(",") if p.strip()]
        ip = hd.get("Cf-Connecting-Ip") or (xff[-1] if xff else "")
        if ip:
            return ip
    return (getattr(h, "client_address", None) or ("local",))[0]


def _locked_now(key, now):
    with _mu:
        if _locked.get(key, 0) > now:
            return True
        _locked.pop(key, None)
    return False


def _record_fail(key, now):
    with _mu:
        recent = [t for t in _fails.pop(key, []) if now - t < WINDOW] + [now]
        if len(recent) >= FAILS:
            _locked[key] = now + LOCK
        else:
            _fails[key] = recent
        for d in (_fails, _locked):
            while len(d) > MAX_KEYS:
                d.pop(next(iter(d)))


def csrf_for(share):
    """访客 CSRF：由库里的 token 摘要派生并绑定 share_id；换分享/换 token 即失效。"""
    return hmac.new(share["token_hash"].encode(), b"tower-share-csrf-v1:" + share["id"].encode(), sha256).hexdigest()


def _sess(sess):
    if sess is not None:
        return sess
    import tower_app.features.web.chat.mirror_sessions as mirror_sessions
    return mirror_sessions


def _find_pane(sess, pane_id, stale_ok=False):
    try:
        groups = sess.sessions(stale_ok=True) if stale_ok else sess.sessions()
    except TypeError:
        groups = sess.sessions()
    return next((p for _, ps in groups or [] for p in ps if p["id"] == pane_id), None)


def _resolve(h, *, sess, stale_ok=False):
    """公共入口检查：Host、IP 锁、token 格式与有效性、会话仍是分享时那一条。
    -> (share, pane, 子路径, query) 或 None（已回复 404/410）。路径里的 token 在此处脱敏。"""
    u = urlsplit(h.path)
    m = ROUTE.match(u.path)
    sub = ALIAS.get((m and m[2]) or "", (m and m[2]) or "")
    h.path = "/share/<redacted>" + sub[:2]  # 之后任何日志/timing 只会看到脱敏路径（至多带 /s /i 两个字符）
    hosts = getattr(h.server, "hosts", None) or getattr(h, "hosts", set())
    now, key = time.time(), _ip(h)
    if not m or not mirror_hosts.host_ok(h.headers.get("Host"), hosts) or _locked_now(key, now):
        _send(h, 404, "not found", "text/plain; charset=utf-8")
        return None
    token = m[1]
    share = store.get_by_token(token, now, active_only=False) if TOKEN_RE.match(token) else None
    if share and not share["revoked"] and not store.is_active(share, now):  # 过期可以救回：说清楚，也不算输错链接
        broker.disconnect(share["id"])
        _send(h, 410, *((guest_status.EXPIRED, TEXT) if sub else (guest_status.page(share), "text/html; charset=utf-8", guest_status.PAGE_CSP)))
        return None
    if not store.is_active(share, now):
        _record_fail(key, now)
        _send(h, 404, "not found", "text/plain; charset=utf-8")
        return None
    if not bridge_api.device_ok(h, share):
        _send(h, 403, bridge_api.WRONG_DEVICE, "text/plain; charset=utf-8")
        return None
    pane = _find_pane(sess, share["pane_id"], stale_ok)
    if stale_ok and (not pane or store.pane_identity(pane) != share["session_identity"]):  # 快照可能是旧的：判失效前按最新的再找一次
        pane = _find_pane(sess, share["pane_id"])
    ident = store.pane_identity(pane) if pane else ""
    if pane and share["exec_policy"] == "sandbox" and share["session_identity"].endswith(":") and pane.get("sid"):
        if store.bind_identity(share["id"], ident):  # 沙箱会话刚建时还没 sid：出现后一次性绑定
            share["session_identity"] = ident
    if not pane or ident != share["session_identity"]:
        broker.disconnect(share["id"])
        _send(h, 410, "分享已失效", "text/plain; charset=utf-8")
        return None
    if now - (share.get("last_seen_at") or 0) > TOUCH_EVERY:
        store.touch(share["id"], now)
    return share, pane, sub, u.query


TEXT = "text/plain; charset=utf-8"


def _base(token):
    return "/share/" + token


def _first(h, share, pane, base):
    """随页面一起给的首份对话：和访客自己取 /s/m 走同一条净化的路；取不到就返回 None，由页面脚本去取。"""
    try:
        code, body, _, _ = sandbox_proxy.get(h, share, pane, "/s/m", "", base, pending=store.count_pending(share["id"]))
    except Exception:  # noqa: BLE001 首份取不到不该让整页打不开
        fail_log.note("访客页首份对话没取到")
        return None
    return body if code == 200 else None


def handle_get(h, *, sess=None):
    """GET/HEAD /share/<token>（原生页）、/s/<子路径>、/i/<图>。"""
    sess = _sess(sess)
    hosts = getattr(h.server, "hosts", None) or getattr(h, "hosts", set())
    if helper_download.handle(h, urlsplit(h.path).path, _send, mirror_hosts.host_ok(h.headers.get("Host"), hosts)):
        return  # 访客助手下载页：公开，不走分享 token
    token = (ROUTE.match(urlsplit(h.path).path) or [None, ""])[1]
    got = _resolve(h, sess=sess, stale_ok=True)
    if not got:
        return
    share, pane, sub, query = got
    if not sub:
        nonce = secrets.token_urlsafe(16)
        first = _first(h, share, pane, _base(token))
        page = sess.page(pane["id"], csrf_for(share), False, guest=True)  # 作用域绑定本分享的 csrf，不是主站 X-Board-Token
        return _send(h, 200, guest_page.build(page, share, csrf_for(share), nonce, first=first, base=_base(token), known=guest_assets.have(h.headers)), "text/html; charset=utf-8", guest_page.csp(nonce))
    if sub.startswith("/_a/"):
        return guest_assets.serve(h, _send, sub, lambda: guest_page.build(sess.page(pane["id"], csrf_for(share), False, guest=True), share, csrf_for(share), "x", base=_base(token)))
    if sub == "/bridge/state":
        return _json(h, *bridge_api.guest_state(share))
    if sub == "/chat":
        after = (parse_qs(query).get("after") or ["0"])[0]
        return _json(h, *share_api.guest_chat_list(share, after))
    if sub.startswith("/chat/img/"):
        code, data, mime = share_api.chat_read_img(share["id"], sub[10:])
        return _send(h, code, data, mime, extra=[("Cache-Control", "private, max-age=3600")] if code == 200 else ())
    if sub.startswith("/theme/"):
        return guest_theme.serve(h, _send, sub[7:], bool(parse_qs(query).get("v")))
    if sub.startswith(("/f/", "/v/", "/session-file/")):
        res = sandbox_proxy.file(h, share, pane, sub, query, _base(token))
        if res:
            _send(h, res[0], res[1], res[2], res[4], extra=res[3])
        return
    if not (sub.startswith("/s/") or sub.startswith("/i/")):
        return _send(h, 404, "not found", TEXT)
    if sub == "/s/m":
        held.settle(share, pane, lambda *a: h._deliver(*a))
    code, body, ctype, extra = sandbox_proxy.get(h, share, pane, sub, query, _base(token), pending=store.count_pending(share["id"]))
    _send(h, code, body, ctype, extra=extra)


def _check_post(h, share, hosts, act):
    """写接口的访客权限闸门 -> None 或 (code, 说明)。三档：readonly 全拒；approve 只放 send/upload；direct 放行完整对话交互，永不放行 close/park/handover。"""
    hd = h.headers
    if not mirror_hosts.origin_ok(hd.get("Origin"), hd.get("Host") or "", hosts):
        return 403, "来源不被允许"
    if not hmac.compare_digest((hd.get("X-Share-Token") or "").encode(), csrf_for(share).encode()):
        return 403, "页面已过期，请刷新后重试"
    if act not in sandbox_proxy.KNOWN_ACTS:
        return 404, "not found"
    if share["mode"] != "interactive":
        return 403, "这条分享是只读的"
    if share["paused"]:
        return 403, "管理员暂时暂停了互动"
    if share["exec_policy"] == "sandbox" and not share["sandboxed"]:
        return 403, "这条分享没有绑定独立沙箱会话，已拒绝投递"
    allowed = sandbox_proxy.DIRECT_ACTS if share["exec_policy"] == "direct" else sandbox_proxy.SAFE_ACTS
    return sandbox_proxy.gate(share, act, allowed)


def handle_post(h, *, deliver, sess=None):
    """POST /share/<token>/s/<动作>：校验 Origin + X-Share-Token + 权限档 -> send 入审批队列或投递，其余动作交原生 _post_s（pane 恒为分享绑定的那条）。"""
    sess = _sess(sess)
    if urlsplit(h.path).path.startswith("/share/_helper/"):  # 访客小软件：凭钥匙，不带 Cookie/Origin；IP 锁与访客页共用
        return bridge_helper.post(h, _ip(h), lambda pid, stale: _find_pane(sess, pid, stale), locked=_locked_now, fail=_record_fail, reply=_json,
                                  host_ok=mirror_hosts.host_ok(h.headers.get("Host"), getattr(h.server, "hosts", None) or getattr(h, "hosts", set())))
    token = (ROUTE.match(urlsplit(h.path).path) or [None, ""])[1]
    got = _resolve(h, sess=sess, stale_ok=urlsplit(h.path).path.endswith("/bridge/poll"))
    if not got:
        return
    share, pane, sub, query = got
    hosts = getattr(h.server, "hosts", None) or getattr(h, "hosts", set())
    if sub in ("/chat", "/chat/img") or sub.startswith("/bridge/"):
        hd = h.headers
        if not mirror_hosts.origin_ok(hd.get("Origin"), hd.get("Host") or "", hosts) or not hmac.compare_digest((hd.get("X-Share-Token") or "").encode(), csrf_for(share).encode()):
            return _json(h, 403, {"ok": False, "error": "页面已过期，请刷新后重试"})
        if sub.startswith("/bridge/"):
            code, obj, extra = bridge_api.guest_post(h, share, sub[8:], read_bridge(h, sub[8:]), base=_base(token), secure=tunnel_auth.is_public_request(hd))
            return _json(h, code, obj, extra)
        try:
            n = int(hd.get("Content-Length") or 0)
            raw = h.rfile.read(n) if 0 < n <= (store.CHAT_IMG_MAX if sub == "/chat/img" else MAX_BODY) else b""
        except (ValueError, OSError):
            raw = b""
        txt = (parse_qs(query).get("text") or [""])[0] if sub == "/chat/img" else ""
        return _json(h, *share_api.guest_chat_post(share, sub == "/chat/img", raw, txt))
    m = re.fullmatch(r"/s/([a-z-]{1,20})", sub)
    if not m:
        return _send(h, 404, "not found", TEXT)
    act = m[1]
    denied = _check_post(h, share, hosts, act)
    if denied:
        return _send(h, denied[0], denied[1], TEXT)
    if act == "send":
        return guest_send.text(h, share, pane, deliver, lambda pid: _find_pane(_sess(None), pid))
    if act != "upload" and switch.busy(share):
        return _send(h, 409, "正在换新助手，等一会儿再试", TEXT)
    if act == "upload":
        if refused := guest_send.upload_refused(h, share["id"]):
            return _send(h, *refused, TEXT)
    code, body, ctype, extra = sandbox_proxy.post(h, share, pane, act, _base(token), sandbox_proxy.Say)
    _send(h, code, body, ctype, extra=extra)
