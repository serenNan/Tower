"""常用词的接口：列出、保存、删除；都回最新的整份清单。"""
import json

from tower_app.plugin_api import JSON, Refused, Reply
from tower_plugins.phrases import store


def _reply(run):
    try:
        status, got = 200, {"rows": run()}
    except Refused as exc:
        status, got = 409, {"error": str(exc)}
    return Reply(json.dumps(got, ensure_ascii=False), status, JSON)


def _bad():
    return Reply(json.dumps({"error": "请求字段无效"}, ensure_ascii=False), 400, JSON)


def listing(ask):
    return _reply(store.load)


def save(ask):
    d = ask.data
    if not isinstance(d, dict) or set(d) != {"id", "name", "text"} or not all(isinstance(v, str) for v in d.values()):
        return _bad()
    return _reply(lambda: store.save(d["name"], d["text"], d["id"]))


def delete(ask):
    d = ask.data
    if not isinstance(d, dict) or set(d) != {"id"} or not isinstance(d["id"], str) or not d["id"]:
        return _bad()
    return _reply(lambda: store.delete(d["id"]))
