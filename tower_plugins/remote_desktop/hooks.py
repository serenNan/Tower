"""远程桌面给会话页提供的「看屏」样式与脚本。"""
from tower_plugins.remote_desktop import ui_screen


def chat_css():
    return ui_screen.CSS


def chat_js():
    return ui_screen.JS
