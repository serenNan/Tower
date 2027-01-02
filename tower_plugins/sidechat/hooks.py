"""hooks.py — 旁聊插件对核心暴露的钩子（对应 plugin.json 的 provides）。"""
from tower_app.features.web.core import mirror_ui_morebtn
from tower_plugins.sidechat import ui


def chat_css():
    return ui.CSS + mirror_ui_morebtn.tuck("#schOpenBtn", "side")


def chat_js():
    return ui.JS


def chat_buttons(pane, tok, guest):
    if not tok or guest or pane.get("readonly"):
        return ""
    return 18, ui.button()


def more_tiles():
    return {"rank": 20, "key": "side", "label": "旁聊", "for": "#schOpenBtn", "icon": "message-circle-dashed"}
