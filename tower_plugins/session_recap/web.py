"""web.py — POST /session-recap/run 路由。"""
import json

from tower_plugins.session_recap import llm

JSON = "application/json"
BODY_MAX = 4096


def _reply(handler, code, payload):
    return handler.reply(code, json.dumps(payload, ensure_ascii=False), JSON)


def post_run(handler, path, _data):
    body = handler._json(BODY_MAX)
    if not isinstance(body, dict):
        return _reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    pane = str(body.get("pane") or "").strip()
    if not pane or len(pane) > 128:
        return _reply(handler, 400, {"ok": False, "error": "缺少会话标识"})
    force = bool(body.get("force"))
    res = llm.summarize(pane, force=force)
    if not res.get("ok"):
        return _reply(handler, 502, res)
    return _reply(handler, 200, res)
