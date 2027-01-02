"""提醒插件 HTTP 接口：GET/POST /reminders。"""
from tower_app.plugin_api import JSON, Reply
from tower_plugins.remind import mirror_remind_api as reminder_api


def reminders_get(_req):
    return Reply(reminder_api.get(), 200, JSON)


def reminders_post(req):
    code, body = reminder_api.post(req.data)
    return Reply(body, code, JSON)
