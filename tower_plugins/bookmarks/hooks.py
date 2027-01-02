"""hooks.py — 消息书签插件对外暴露的钩子。"""
from tower_app.features.web.core import mirror_ui_morebtn
from tower_plugins.bookmarks import ui


def chat_css():
    return ui.CSS + mirror_ui_morebtn.tuck("#bmOpenBtn", "bm")


def chat_js():
    return ui.JS


def chat_buttons(pane, tok, guest):
    if not tok or guest:
        return ""
    return 17, ui.button()


def more_tiles():
    return {"rank": 10, "key": "bm", "label": "书签", "for": "#bmOpenBtn", "icon": "bookmark", "count": "#bmBadge"}
