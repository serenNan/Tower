"""hooks.py — 会话内搜索插件对外暴露的钩子。"""
from tower_plugins.chat_search import ui


def chat_css():
    return ui.CSS


def chat_js():
    return ui.JS


def chat_buttons(pane, tok, guest):
    if not tok or guest:
        return ""
    return 18, ui.button()
