"""待办插件 HTTP 路由：GET /todo、GET /todo/m、POST /todo。"""
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.features.web.core.mirror_csp import CSP_BOARD
from tower_app.plugin_api import JSON, TEXT
from tower_plugins.todo import mirror_backlog_ui as ui


def todo_get(handler, path, csrf):
    body, ctype = ui.get(path, csrf)
    return handler.reply(200, body, ctype, csp=CSP_BOARD)


def todo_post(handler, path, csrf):
    data = handler._json(4096)
    code, body = ui.post(data)
    if code == 200:
        plugins.tell("todo.changed", {})
        plugins.ask("remind.publish", safe=True)
    return handler.reply(code, body, JSON if code in (200, 409) else TEXT)
