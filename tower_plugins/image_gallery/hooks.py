"""hooks.py — 会话图片插件对外暴露的钩子。"""
from tower_app.features.web.core import mirror_ui_morebtn
from tower_plugins.image_gallery import ui


def chat_css():
    return ui.CSS + mirror_ui_morebtn.tuck("#igOpenBtn", "ig")


def chat_js():
    return ui.JS


def chat_buttons(pane, tok, guest):
    if not tok or guest:
        return ""
    return 17.5, ui.button()


def menu_items(pane, tok):
    return ui.menu_item() if tok else ""


def more_tiles():
    return {"rank": 12, "key": "ig", "label": "图片", "for": "#igOpenBtn", "icon": "images", "count": "#igBadge"}
