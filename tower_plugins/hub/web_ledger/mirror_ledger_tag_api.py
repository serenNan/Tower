"""mirror_ledger_tag_api.py — 「待你指示」列表里人工改紧急标签：`POST /ledger/tag`。

只收 `{id, pane, created, tag}`，tag 是 urgent/normal/later，落到台账 quadrant（q1/q2/q4）；
身份按 id+pane+created 三元在台账锁内核对，写入走 tasks_commands.cmd_set（与标题写入口同一条路）。
"""
import argparse
import json

import tower_plugins.hub.ledger.tasks_commands as commands
import tower_plugins.hub.web_ledger.mirror_ledger_title_api as title_api
from tower_app.features.web.core import session_meta

FIELDS = ("id", "pane", "created", "tag")
QUADRANT = {"urgent": "q1", "normal": "q2", "later": "q4"}
BODY_MAX = 512


def _err(code, error):
    return code, json.dumps({"ok": False, "error": error}, ensure_ascii=False)


def post(body):
    """路由入口 -> (code, json 文本)。"""
    if not isinstance(body, dict) or set(body) != set(FIELDS) or not all(isinstance(body[k], str) for k in FIELDS):
        return _err(400, "body 必须是 {id, pane, created, tag} 四个字符串")
    if body["tag"] not in QUADRANT:
        return _err(400, "tag 只能是 urgent/normal/later")
    blocked = title_api.preview_ready()
    if blocked:
        return _err(503, blocked)
    api = title_api._tasks_module()
    try:
        tid = api.task_ids.parse_id(body["id"].strip())
    except ValueError as exc:
        return _err(400, str(exc))
    args = argparse.Namespace(id=tid, quadrant=QUADRANT[body["tag"]], expect={"pane": body["pane"], "created": body["created"]})
    try:
        commands.cmd_set(api, args)
    except (LookupError, ValueError) as exc:
        return _err(409, str(exc))
    if body["pane"].strip():
        session_meta.set_tag(body["pane"].strip(), body["tag"])
    return 200, json.dumps({"ok": True, "tag": body["tag"]}, ensure_ascii=False)
