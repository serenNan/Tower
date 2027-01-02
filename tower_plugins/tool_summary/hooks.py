"""hooks.py — 折叠步骤人话摘要插件对外暴露的钩子。"""
from tower_plugins.tool_summary import ui


def chat_css():
    return ui.CSS


def chat_js():
    return ui.JS
