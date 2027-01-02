"""交接插件的网页路由与会话动作入口。"""
import re

from tower_app.features.web.core.mirror_csp import TEXT
from tower_plugins.handover import mirror_handover_api as api

_STATUS = re.compile(r"/handover/([^/]+)/status")


def get_sub(handler, path, tok):
    m = _STATUS.fullmatch(path)
    if not m:
        return handler.reply(404, "not found", TEXT)
    return api.get_status(handler, m.group(1))


def post_handover(handler, pane_id):
    return api.post_handover(handler, pane_id, handler._json(api.BODY_MAX))
