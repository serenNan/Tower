"""闲置休眠插件给核心提供的钩子与后台启停。"""
from tower_plugins.sleep import mirror_sleep_api as api
from tower_plugins.sleep import mirror_sleep_ui as ui
from tower_plugins.sleep import sleep_daemon as daemon
from tower_plugins.sleep import sleep_store as store


def start():
    import tower_app.features.web.chat.mirror_sessions as sess  # 只有看板进程有；发消息的独立进程只用 touch_activity
    daemon.start(sess.sessions)


def stop():
    daemon.stop()


def page_css():
    return ui.CSS


def page_js():
    return ui.JS


def chat_feed(pane, part):
    daemon.touch_viewed(pane["id"])
    return {"sleep": api.info_for_pane(pane)}


def _eligible(pane, tok, guest):
    return bool(tok) and not guest and not pane.get("readonly", False) and bool(pane.get("sid"))


def chat_button(pane, tok, guest, data):
    if not _eligible(pane, tok, guest):
        return ""
    return ui.button(pane["id"], (data or {}).get("sleep"))


def chat_menu_item(pane, tok, data):
    if not _eligible(pane, tok, False):
        return ""
    return 40, ui.menu_item(pane["id"], (data or {}).get("sleep"))  # 排在接管前面


def chat_dialog(pane, tok, guest, data):
    if not _eligible(pane, tok, guest):
        return ""
    if not ui.button(pane["id"], (data or {}).get("sleep")):
        return ""
    return ui.dialog((data or {}).get("sleep"))


def chat_notice(pane, data, tok, guest):
    if not _eligible(pane, tok, guest):
        return ""
    return ui.suggest_bar(pane["id"], (data or {}).get("sleep"))


def suggested():
    """给会话列表：返回一个判断函数，没有建议或关掉建议时返回 None。"""
    cfg = store.get_config()
    marked = store.get_suggestions() if cfg.get("enabled", True) else {}
    return (lambda row: row["id"] in marked and not store.is_blacklisted(row, cfg)) if marked else None


def exempt_names():
    """不提示休眠的会话名（也可能是窗格编号）。"""
    return set(store.get_config()["blacklist"])


def set_exempt(name, on):
    store.toggle_blacklist(name, exempt=on)
    return True


def touch_activity(pane_id):
    store.touch_activity(pane_id)
