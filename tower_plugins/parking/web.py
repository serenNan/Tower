"""停放插件的网页路由与动作入口（对应 plugin.json 的 routes 与 provides）。"""
import re

from tower_app.features.web.core.mirror_csp import TEXT
from tower_app.features.web.core import mirror_ledger_views as ledger_views, mirror_plugins
from tower_plugins.parking import mirror_park_actions as actions
from tower_plugins.parking import mirror_park_api as api
from tower_plugins.parking import mirror_parked as parked

_GET_SUB = re.compile(r"/parking/([^/]+)/(status|doc)")
_POST_RESUME = re.compile(r"/parking/([0-9a-f-]{36})/resume")
_POST_ACT = re.compile(r"/parking/([0-9a-f-]{36})/(confirm|delete)")


def get_parking(handler, path, tok):
    ledger = mirror_plugins.route("GET", "/ledger")
    if ledger is None or not mirror_plugins.on(ledger[0]):  # 台账页归总管派活插件，没装或没开就用停放自己的页面
        return api.get_list(handler, tok)
    return handler.reply(302, "", TEXT, [("Location", ledger_views.url(handler.path, "parked"))])


def get_feed(handler, path, tok):
    return api.get_feed(handler, tok)


def get_sub(handler, path, tok):
    m = _GET_SUB.fullmatch(path)
    if not m:
        return handler.reply(404, "not found", TEXT)
    if m.group(2) == "status":
        return api.get_status(handler, m.group(1))
    return api.get_doc(handler, m.group(1))


def post_sub(handler, path, _data):
    m = _POST_RESUME.fullmatch(path)
    if m:
        return api.post_resume(handler, m.group(1), handler._json(api.BODY_MAX))
    m = _POST_ACT.fullmatch(path)
    if m:
        return getattr(actions, "post_" + m.group(2))(handler, m.group(1), handler._json(api.BODY_MAX))
    return handler.reply(404, "not found", TEXT)


def post_park(handler, pane_id):
    return api.post_park(handler, pane_id, handler._json(api.BODY_MAX))


def post_sessions_resume(handler, path):
    return parked.post(handler, path)


def post_sessions_hint(handler, path):
    return parked.post_hint(handler, path)
