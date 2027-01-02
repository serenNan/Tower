"""闲置休眠插件的网页路由与会话动作入口。"""
import tower_app.features.web.chat.mirror_sessions as sess
from tower_plugins.sleep import mirror_sleep_api as api

JSON = "application/json"


def get_config(handler, path, tok):
    return handler.reply(*api.get_config(), JSON)


def post_config(handler, path, _data):
    return handler.reply(*api.post_config(handler._json(api.BODY_MAX)), JSON)


def post_sleep(handler, pane_id):
    return handler.reply(*api.post_sleep(pane_id, lambda: sess.sessions(force=True)), JSON)


def post_wake(handler, pane_id):
    return handler.reply(*api.post_wake(pane_id), JSON)


def post_dismiss(handler, pane_id):
    return handler.reply(*api.post_dismiss(pane_id), JSON)


def post_exempt(handler, pane_id):
    return handler.reply(*api.post_exempt(pane_id, handler._json(api.BODY_MAX), lambda: sess.sessions()), JSON)
