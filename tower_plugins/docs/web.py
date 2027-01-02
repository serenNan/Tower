"""讲解页插件的网页路由入口（对应 plugin.json 的 routes）。"""
import json
import os
from urllib.parse import parse_qs, unquote, urlsplit

from tower_app.features.web.core import mirror_docs as docs
from tower_app.features.web.core.mirror_csp import CSP_BOARD, TEXT
from tower_plugins.docs import mirror_annot_api as annot_api, mirror_docs_pins as docs_pins, mirror_docs_view as docs_view, mirror_live as live, mirror_ver_api as ver_api

JSON = "application/json"


def docs_get(handler, path, tok):
    """/docs 目录、/docs/r 阅读器、/docs/m 刷新 JSON。"""
    q = parse_qs(urlsplit(handler.path).query)
    full, doc = "1" in q.get("full", ()), (q.get("doc") or [""])[0]
    res = docs_view.get(path, tok, full, doc)
    return handler.reply(200, *res, csp=CSP_BOARD)


def ver_get(handler, path, tok):
    """/docs/ver 改动对比：存下并列出各版、取某一版。"""
    code, body, ctype, csp = ver_api.get(handler.path)
    return handler.reply(code, body, ctype, csp=csp)


def annot_get(handler, path, tok):
    code, body = annot_api.get(handler.path)
    return handler.reply(code, body, JSON if code == 200 else TEXT, csp=CSP_BOARD)


def annot_post(handler, path, _data):
    code, body = annot_api.post(handler._json(annot_api.BODY_MAX))
    return handler.reply(code, body, JSON if code == 200 else TEXT)


def pins_post(handler, path, _data):
    code, body = docs_pins.post(handler._json(docs_pins.BODY_MAX))
    return handler.reply(code, body, JSON)


def version_get(handler, path, tok):
    """GET /v/<栏目>/<相对路径> 与 /v/pinned/<id>：讲解页实时变更探测。"""
    tail = path[3:]
    col, sep, raw_rel = tail.partition("/")
    if not sep or not col or not raw_rel:
        return handler.reply(404, "not found", TEXT)
    rel = unquote(raw_rel)
    if col == "pinned":
        no_store = [("Cache-Control", "no-store")]
        entry = docs_pins.get_entry(rel)
        if entry is None:
            return handler.reply(404, "not found", TEXT, extra=no_store)
        real = docs_pins.locate(rel)
        if real is None:
            return handler.reply(200, json.dumps({"m": "missing", "latest": f"/f/pinned/{rel}"}), JSON, extra=no_store)
        try:
            mt = str(os.stat(real).st_mtime_ns)
        except OSError:
            mt = "missing"
        return handler.reply(200, json.dumps({"m": mt, "latest": f"/f/pinned/{rel}"}), JSON, extra=no_store)
    real = docs.locate(col, rel)
    if real is None:
        return handler.reply(404, "not found", TEXT)
    return handler.reply(200, live.probe(col, real), JSON)
