"""mirror_mode.py — 读屏底栏取当前权限模式（Shift+Tab 循环切换的那个），全部问对应工具的接入插件。"""
import tower_app.features.sessions.ai as ai
from tower_app.features.web.core.mirror_approve import read_screen


def read(pane):
    if not ai.can(pane, "mode"):
        return None
    return ai.call(pane, "mode", read_screen(pane["id"]))
