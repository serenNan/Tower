"""通知插件 HTTP 接口：/bark-panes、/desktop-panes、/bark-switch、/notify-inbox。"""
from tower_app.plugin_api import JSON, Reply
from tower_plugins.notify import bark_switch, mirror_bark_api as bark_api, mirror_notify_inbox as inbox


def bark_get(_req):
    return Reply(bark_api.get(), 200, JSON)


def bark_post(req):
    code, body = bark_api.post(req.data)
    return Reply(body, code, JSON)


def desktop_get(_req):
    return Reply(bark_api.get("desktop"), 200, JSON)


def desktop_post(req):
    code, body = bark_api.post(req.data, "desktop")
    return Reply(body, code, JSON)


def switch_get(_req):
    return Reply(bark_switch.get(), 200, JSON)


def switch_post(req):
    code, body = bark_switch.post(req.data)
    return Reply(body, code, JSON)


def inbox_get(_req):
    return Reply(inbox.get(), 200, JSON)


def inbox_post(req):
    code, body = inbox.post(req.data)
    return Reply(body, code, JSON)
