"""web.py — 消息书签路由：POST /bookmarks/{list,toggle,note}。"""
import json

from tower_plugins.bookmarks import store

JSON = "application/json"
BODY_MAX = 4096


def _reply(handler, code, payload):
    return handler.reply(code, json.dumps(payload, ensure_ascii=False), JSON)


def _pane(body):
    if not isinstance(body, dict):
        return ""
    pane = str(body.get("pane") or "").strip()
    return pane if (pane and len(pane) <= 128) else ""


def post_list(handler, path, _data):
    body = handler._json(BODY_MAX)
    pane = _pane(body)
    if not pane:
        return _reply(handler, 400, {"ok": False, "error": "缺少会话标识"})
    return _reply(handler, 200, {"ok": True, "items": store.list_items(pane)})


def post_toggle(handler, path, _data):
    body = handler._json(BODY_MAX)
    pane = _pane(body)
    if not pane:
        return _reply(handler, 400, {"ok": False, "error": "缺少会话标识"})
    msg_id = str(body.get("id") or "").strip()
    if not msg_id or len(msg_id) > 96:
        return _reply(handler, 400, {"ok": False, "error": "缺少消息标识"})
    bookmarked, items = store.toggle_item(
        pane,
        msg_id,
        turn_id=str(body.get("turn_id") or ""),
        role=str(body.get("role") or "ai"),
        snippet=str(body.get("snippet") or ""),
        time_label=str(body.get("time") or ""),
    )
    if bookmarked is None:
        return _reply(handler, 500, {"ok": False, "error": "书签保存失败"})
    return _reply(handler, 200, {"ok": True, "bookmarked": bookmarked, "items": items})


def post_note(handler, path, _data):
    body = handler._json(BODY_MAX)
    pane = _pane(body)
    if not pane:
        return _reply(handler, 400, {"ok": False, "error": "缺少会话标识"})
    msg_id = str(body.get("id") or "").strip()
    if not msg_id or len(msg_id) > 96:
        return _reply(handler, 400, {"ok": False, "error": "缺少消息标识"})
    ok, items = store.set_note(pane, msg_id, str(body.get("note") or ""))
    if ok is None:
        return _reply(handler, 500, {"ok": False, "error": "备注保存失败"})
    if not ok:
        return _reply(handler, 404, {"ok": False, "error": "未找到该书签", "items": items})
    return _reply(handler, 200, {"ok": True, "items": items})
