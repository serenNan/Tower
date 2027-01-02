"""hooks.py — 会话回顾插件对外暴露的钩子。"""
from tower_app.features.web.core import mirror_ui_morebtn
from tower_plugins.session_recap import ui


def chat_css():
    return ui.CSS + mirror_ui_morebtn.tuck("#srOpenBtn", "recap")


def chat_js():
    return ui.JS


def chat_buttons(pane, tok, guest):
    if not tok or guest:
        return ""
    return 19, ui.button()


def more_tiles():
    return {"rank": 30, "key": "recap", "label": "近期完成", "for": "#srOpenBtn", "icon": "history"}
