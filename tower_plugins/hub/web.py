"""总管派活插件网页入口：/ledger、/ledger/m、POST /ledger/title、POST /ledger/tag。"""
from tower_app.features.web.core import mirror_ui_hold as hold, mirror_ui_reload as reload_ui
from tower_app.features.web.core.mirror_csp import CSP_BOARD
from tower_plugins.hub.web_ledger import (
    mirror_ledger_page as ledger_page_mod,
    mirror_ledger_tag_api as ledger_tag_mod,
    mirror_ledger_title_api as ledger_title_mod,
)

JSON = "application/json"


def ledger_page(handler, path, csrf):
    body, kind = ledger_page_mod.get(handler.path, csrf)
    if kind.startswith("text/html"):   # 导航里没有台账，外壳不会给它带自动刷新和「先别刷」，自己带上
        body = body.replace('<meta charset="utf-8">', '<meta charset="utf-8">' + reload_ui.script() + f'<script id="mirror-hold">{hold.JS}</script>', 1)
    return handler.reply(200, body, kind, csp=CSP_BOARD)


def ledger_title(handler, path, _unused):
    body = handler._json(ledger_title_mod.BODY_MAX)
    if body is None:
        return handler.reply(400, ledger_title_mod.error_json("body 必须是 JSON 对象（id/pane/created/title 四个字符串）"), JSON)
    return handler.reply(*ledger_title_mod.post(body), JSON)


def ledger_tag(handler, path, _unused):
    return handler.reply(*ledger_tag_mod.post(handler._json(ledger_tag_mod.BODY_MAX)), JSON)
