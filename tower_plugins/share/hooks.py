"""分享插件给核心提供的口子，登记在 plugin.json 的 provides。"""
from tower_plugins.share import chat_ui, store, ui_modal

_LIST_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
              'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
              '<path d="M12 15V4M8 8l4-4 4 4M5 12v6.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V12"/></svg>')
_LIST_MARK = f'<i class="ct ut shared" role="img" title="分享中" aria-label="分享中">{_LIST_ICON}</i>'


def chat_css():
    return ui_modal.CSS + chat_ui.CHAT_CSS


def chat_js():
    return ui_modal.JS + chat_ui.CHAT_JS


def chat_buttons(pane, tok, guest=False):
    if not tok or guest or not pane.get("sid"):
        return ""
    return ui_modal.button(pane["id"])


def chat_menu_items(pane, tok):
    if not pane.get("sid"):
        return ""
    return ui_modal.menu_item(pane["id"])


def chat_list_marks():
    return {pid: _LIST_MARK for pid in store.active_shared_panes()}
