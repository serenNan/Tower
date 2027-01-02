"""GET/POST /reminders；Host、Origin、CSRF在mirror_server统一验证。"""
import tower_app.features.coordination.ledger.task_id as ids
import json, re, time

import tower_plugins.remind.mirror_remind as runtime
import tower_plugins.remind.mirror_remind_store as store

PANE = re.compile(r"w[0-9A-Za-z]{1,8}:p[0-9A-Za-z]{1,8}\Z")
FIELDS = {"set": {"op", "note", "at", "pane"}, "update": {"op", "id", "note", "at"},
          **{op: {"op", "id"} for op in ("snooze", "done", "delete", "ack")}}
FIELDS["ack"].add("at")


def _pane(pid):
    if not pid:
        return {}
    import tower_app.features.web.chat.mirror_sessions as sess
    pane = next((p for _, ps in sess.sessions() or [] for p in ps if p["id"] == pid), None)
    if pane is None:
        return None
    import tower_app.features.web.home.mirror_links as mirror_links
    task = mirror_links._line(pid)
    match = re.match(r"#([0-9]+|[A-Z]+)\b", pane.get("name", ""))
    return {**pane, "task": task.get("id") if task else ids.normalize(match[1]) if match else None}


def get():
    return json.dumps(runtime.snapshot(), ensure_ascii=False)


def todo_post(data):
    from tower_app.features.web.core import mirror_plugins as plugins
    code, body = plugins.ask("todo.post", data, default=(404, "not found"), safe=True)
    if code == 200:
        runtime.publish()
    return code, body


def post(data, now=None):
    now = time.time() if now is None else now
    if not isinstance(data, dict) or not isinstance(data.get("op"), str):
        return 400, "bad request"
    op = data["op"]
    fields = FIELDS.get(op)
    if fields is None or set(data) - fields:
        return 400, "bad request"
    if op != "set" and (not isinstance(data.get("id"), str) or not 1 <= len(data["id"]) <= 64):
        return 400, "bad request"
    if op == "ack" and "at" in data:
        try:
            store.timestamp(data["at"])
        except (ValueError, TypeError, OverflowError, OSError):
            return 400, "bad request"
    if op in ("set", "update"):
        if not isinstance(data.get("note"), str) or not 1 <= len(data["note"].strip()) <= 500:
            return 400, "bad request"
        try:
            at = store.timestamp(data.get("at"))
        except (ValueError, TypeError, OverflowError, OSError):
            return 400, "bad request"
        if not now < at <= now + 366 * 86400:
            return 400, "提醒时间须在未来一年内"
    if op == "set":
        pid = data.get("pane", "")
        if not isinstance(pid, str) or pid and not PANE.fullmatch(pid):
            return 400, "bad request"
        pane = _pane(pid)
        if pane is None:
            return 404, "找不到会话"
        store.create(data["note"], at, pane, now)
        ok = True
    else:
        ok = store.apply(op, data["id"], text=data.get("note"), at=data.get("at"), now=now)
    payload = runtime.publish(now)
    return (200 if ok else 409), json.dumps(payload, ensure_ascii=False)
