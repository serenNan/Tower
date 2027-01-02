"""分享插件的网页接口与后台生命周期入口（对应 plugin.json 的 routes / start / stop）。"""
import json
from urllib.parse import parse_qs, urlsplit

from tower_app.features.web.core.mirror_csp import CSP_BOARD
from tower_plugins.share import api as share_api, bridge_socket, sandbox_http, switch


def _reply(handler, res):
    return handler.reply(res[0], json.dumps(res[1], ensure_ascii=False), "application/json", csp=CSP_BOARD)


def start():
    bridge_socket.start()


def stop():
    bridge_socket.stop()


def public_get(handler):
    sandbox_http.handle_get(handler)


def public_post(handler, deliver):
    sandbox_http.handle_post(handler, deliver=deliver)


def shares_list(handler, path, tok):
    pane = (parse_qs(urlsplit(handler.path).query).get("pane") or [""])[0]
    return _reply(handler, share_api.list_shares(pane))


def shares_create(handler, path, _data):
    return _reply(handler, share_api.create(handler._json(4096), find_pane=lambda pid: handler._pane(pid, force=True)))


def shares_update(handler, path, _data):
    return _reply(handler, share_api.update(handler._json(4096), find_pane=lambda pid: handler._pane(pid, force=True)))


def switch_options(handler, path, tok):
    sid = (parse_qs(urlsplit(handler.path).query).get("id") or [""])[0]
    return _reply(handler, switch.options(sid, find_pane=lambda pid: handler._pane(pid, force=True)))


def switch_act(handler, path, _data):
    return _reply(handler, switch.act(handler._json(1024), find_pane=lambda pid: handler._pane(pid, force=True)))


def move_session(job):
    return switch.move_session(job)


def shares_revoke(handler, path, _data):
    return _reply(handler, share_api.revoke(handler._json(1024)))


def shares_bridge(handler, path, _data):
    return _reply(handler, share_api.bridge_action(handler._json(1024)))


def shares_approve(handler, path, _data):
    return _reply(handler, share_api.approve(handler._json(1024), deliver=handler._deliver,
                                             find_pane=lambda pid: handler._pane(pid, force=True)))


def chat_list(handler, path, tok):
    q = parse_qs(urlsplit(handler.path).query)
    return _reply(handler, share_api.chat_list((q.get("pane") or [""])[0], (q.get("share_id") or [""])[0], (q.get("after") or ["0"])[0]))


def chat_send(handler, path, _data):
    return _reply(handler, share_api.chat_send(handler._json(8192)))


def chat_img_get(handler, path, tok):
    q = parse_qs(urlsplit(handler.path).query)
    code, data, mime = share_api.chat_read_img((q.get("share_id") or [""])[0], (q.get("name") or [""])[0])
    return handler.reply(code, data, mime, extra=[("Cache-Control", "private, max-age=3600")] if code == 200 else ())


def chat_img_post(handler, path, _data):
    q = parse_qs(urlsplit(handler.path).query)
    sid, txt = (q.get("share_id") or [""])[0], (q.get("text") or [""])[0]
    try:
        n = int(handler.headers.get("Content-Length") or 0)
        raw = handler.rfile.read(n) if 0 < n <= (10 << 20) else b""
    except (ValueError, OSError):
        raw = b""
    return _reply(handler, share_api.chat_send_img(sid, "owner", raw, txt))
