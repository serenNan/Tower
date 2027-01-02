"""通知插件口子与事件处理。"""
import threading

from tower_plugins.notify import (
    bark_switch,
    mirror_bark_store as channels,
    mirror_native_notify as native_notify,
    mirror_push,
    mirror_ui_bark as bark_ui,
    mirror_ui_bark_switch as bark_switch_ui,
    tg_bark,
)


def page_inject():
    return bark_ui.inject


def page_css():
    return (
        bark_switch_ui.CSS
        + f'.lt-menu [data-covered=true]::after{{content:"{bark_ui.COVERED}";font-size:11px;color:var(--faint)}}'
        + '.lt-menu [data-covered=true]>svg{display:none}'
    )


def chat_buttons(pane, tok, guest):
    if not tok or guest or pane.get("readonly"):
        return ""
    return 10, bark_ui.button()


def settings_panel():
    return {"cat": "notify", "html": bark_switch_ui.PANEL}


def list_state(groups):
    """桌面通知默认开，只标关掉的；组长关了整条线都算关。"""
    muted, result = set(channels.muted()), {}
    for _, panes in groups:
        for pane in panes:
            root = pane.get("line_root") if pane.get("line_task") else None
            title = bark_ui.LINE_OFF if root != pane["id"] and root in muted else bark_ui.OFF if pane["id"] in muted else ""
            bell = f'<i class="ct ut notify-mark" role="img" title="{title}" aria-label="{title}">{bark_ui.BELL_OFF}</i>' if title else ""
            result[pane["id"]] = (root if root != pane["id"] else None, bell)
    return result


def move_pane(old_pane, new_pane):
    results = {channel: channels.move_pane(old_pane, new_pane, channel)
               for channel in ("bark", "desktop")}
    if "moved" not in results.values():
        results["already" if "already" in results.values() else "not_applicable"] = True
    return {"ok": True, **results}


def allowed(kind):
    return bark_switch.allowed(kind)


def push_start(base_url, push_url):
    return mirror_push.start(base_url, push_url)


def on_remind_due(item):
    """提醒到点事件：原生通知（macOS 弹窗）。"""
    return native_notify.notify(item)


def on_notify(data):
    """通用/插件通知事件：放后台线程发 Bark，不阻塞调用方；命令行里发也会等它发完再退出（最多一两秒）。
    sync=True 当场发完并回报成没成，给要按结果重报的后台任务用。"""
    title = str(data.get("title") or "")
    body = str(data.get("body") or "")
    kind = str(data.get("kind") or "tg")
    path = str(data.get("path") or "")
    if not title and not body:
        return
    if data.get("sync"):
        return bool(tg_bark.notify(title, body, kind, path, tg_bark.PATIENT_TIMEOUT))  # 没推成、被关掉都如实说没送到
    threading.Thread(target=tg_bark.notify, args=(title, body, kind, path), daemon=False, name="notify-event").start()


def on_session_error(data):
    """会话/常驻报错事件：放后台线程发 Bark。"""
    title = str(data.get("title") or data.get("name") or "出错")
    body = str(data.get("body") or "")
    kind = str(data.get("kind") or "resident")
    path = str(data.get("path") or "")
    if data.get("sync"):
        tg_bark.bark_notify(title, body, kind, path)
        return
    threading.Thread(target=tg_bark.bark_notify, args=(title, body, kind, path), daemon=False, name="notify-error").start()
