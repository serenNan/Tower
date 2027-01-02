"""Telegram 插件口子：供台账和桌面监控调用 Bot API 与读取群号。"""
from tower_plugins.telegram import tg_api


def api(method, params):
    return tg_api.tg_api(method, **(params or {}))


def chat():
    return tg_api.tg_chat()
