"""web.py — POST /image-gallery/list：本会话的图片清单。"""
import json

from tower_plugins.image_gallery import gallery

JSON = "application/json"


def post_list(handler, _path, _data):
    body = handler._json(1024)
    pane = str(body.get("pane") or "").strip() if isinstance(body, dict) else ""
    if not pane or len(pane) > 128:
        return handler.reply(400, json.dumps({"ok": False, "error": "缺少会话标识"}, ensure_ascii=False), JSON)
    got = gallery.listing(pane)
    return handler.reply(200 if got["ok"] else 502, json.dumps(got, ensure_ascii=False), JSON)
