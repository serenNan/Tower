"""微信只读查询：程序坞未读角标 + 后台离线本地识字（零注入、零点击、不落盘保存截图）。"""
from .reader import dock_unread, format_spoken, overview, status

__all__ = ['dock_unread', 'status', 'overview', 'format_spoken']
