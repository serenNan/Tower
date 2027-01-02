"""web.py — POST /chat-search/query 与 GET /chat-search/all 路由。"""
import json
from urllib.parse import parse_qs, urlsplit

from tower_plugins.chat_search import cross, search

JSON = "application/json"
BODY_MAX = 4096


def _reply(handler, code, payload):
    return handler.reply(code, json.dumps(payload, ensure_ascii=False), JSON)


def post_query(handler, path, _data):
    body = handler._json(BODY_MAX)
    if not isinstance(body, dict):
        return _reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    pane = str(body.get("pane") or "").strip()
    if not pane or len(pane) > 128:
        return _reply(handler, 400, {"ok": False, "error": "缺少会话标识"})
    q = str(body.get("q") or "").strip()
    if len(q) > search.MAX_QUERY_LEN:
        q = q[: search.MAX_QUERY_LEN]
    scope = str(body.get("scope") or "all").strip()
    res = search.query(pane, q, scope=scope)
    return _reply(handler, 200, res)


def get_query_all(handler, path, _data):
    raw_url = getattr(handler, "path", "") or path
    qs = parse_qs(urlsplit(raw_url).query)
    q = (qs.get("q") or [""])[0].strip()[: search.MAX_QUERY_LEN]
    scope = (qs.get("scope") or ["all"])[0].strip()
    role = (qs.get("role") or ["all"])[0].strip()
    raw_lim = (qs.get("limit") or [""])[0].strip()
    res = cross.query_all(q, scope=scope, role=role, limit=raw_lim or cross.DEFAULT_LIMIT)
    return _reply(handler, 200, res)
