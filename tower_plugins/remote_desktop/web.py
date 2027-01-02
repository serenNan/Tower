"""远程桌面路由入口：GET /remote/crossdesk。CSP 只对这一页放宽 frame-src。"""
import re
from urllib.parse import parse_qs, urlsplit

from tower_app.features.web.core.mirror_session_id import SESSION_RE
from tower_plugins.remote_desktop import crossdesk


def page(handler, _path, _tok):
    cfg = crossdesk.config()
    pane = parse_qs(urlsplit(handler.path).query).get("pane", [""])[0]
    if not re.fullmatch(SESSION_RE, pane):
        pane = ""
    return handler.reply(200, crossdesk.page(pane, cfg), csp=crossdesk.csp(cfg))
