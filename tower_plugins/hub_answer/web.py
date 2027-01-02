"""总管处答题的接口：列问题、送答案。"""
import json

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.plugin_api import JSON, Reply
from tower_plugins.hub_answer import deliver, questions

BODY_MAX = 32768


def _dump(data):
    return json.dumps(data, ensure_ascii=False)


def listing(ask):
    pane_id = (ask.query.get("pane") or [""])[0]
    groups = sess.sessions(stale_ok=True)
    pane = next((p for _, ps in groups or [] for p in ps if p["id"] == pane_id), None)
    hub = questions.boss_hub(pane) if pane else ""
    rows = questions.listing(hub) if hub else []
    if groups is None or rows is None:
        return Reply(_dump({"error": "会话服务暂不可用"}), 503, JSON)
    return Reply(_dump({"rows": rows}), type=JSON)


def send(handler, _path, _data):
    body = deliver.parse(handler._json(BODY_MAX))
    code, got = deliver.send(body) if body else (400, {"error": "请求字段无效"})
    return handler.reply(code, _dump(got), JSON)
