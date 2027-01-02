"""进度预测插件 HTTP 路由：GET /observer/m。"""
import json

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.plugin_api import JSON, TEXT
from tower_plugins.forecast.session_observer import SERVICE


def observer_m(handler, path, csrf):
    groups = sess.sessions()
    if groups is None:
        return handler.reply(503, "会话暂不可用", TEXT)
    return handler.reply(200, json.dumps(SERVICE.snapshot(groups)), JSON)
