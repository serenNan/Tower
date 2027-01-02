"""微信插件给核心（如语音前台）提供的只读查询口子。"""
from tower_plugins.wechat import reader


def dock_unread():
    return reader.dock_unread()


def overview(query='', limit=10):
    return reader.overview(query=query, limit=limit)


def format_spoken(result):
    return reader.format_spoken(result)
