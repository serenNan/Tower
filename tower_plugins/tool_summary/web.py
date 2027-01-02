"""web.py — POST /tool-summary/batch 路由（非阻塞批量查缓存并异步入队生成）。"""
import json

import tower_app.features.web.chat.mirror_sessions as sess
from tower_plugins.tool_summary import llm

JSON = "application/json"
BODY_MAX = 65536
MAX_GROUPS = 40
MAX_IDS = 80


def _reply(handler, code, payload):
    return handler.reply(code, json.dumps(payload, ensure_ascii=False), JSON)


def _find_agent(pane_id):
    if not pane_id:
        return ""
    try:
        try:
            groups = sess.sessions(stale_ok=True)
        except TypeError:
            groups = sess.sessions()
        for _, items in groups or []:
            for row in items or []:
                if row.get("id") == pane_id:
                    return str(row.get("agent") or "").strip()
    except Exception:
        return ""
    return ""


def _sanitize_groups(raw_groups):
    out = []
    for item in (raw_groups or [])[:MAX_GROUPS]:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()[:96]
        ids = [str(x).strip()[:96] for x in (item.get("ids") or [])[:MAX_IDS] if str(x or "").strip()]
        if not key or not ids:
            continue
        raw_steps = item.get("steps")
        steps = []
        if isinstance(raw_steps, list):
            for st in raw_steps[: llm.MAX_STEPS_IN_PROMPT]:
                if isinstance(st, dict):
                    steps.append(
                        {
                            "v": str(st.get("v") or "")[:16],
                            "o": str(st.get("o") or "")[:120],
                            "m": str(st.get("m") or "")[:24],
                            "err": bool(st.get("err")),
                        }
                    )
                elif isinstance(st, str) and st.strip():
                    steps.append(st.strip()[:140])
        out.append(
            {
                "key": key,
                "ids": ids,
                "steps": steps,
                "context": str(item.get("context") or "")[:200],
            }
        )
    return out


def post_batch(handler, path, _data):
    body = handler._json(BODY_MAX)
    if not isinstance(body, dict):
        return _reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    pane = str(body.get("pane") or "").strip()
    if not pane or len(pane) > 128:
        return _reply(handler, 400, {"ok": False, "error": "缺少会话标识"})
    raw_groups = body.get("groups")
    if not isinstance(raw_groups, list):
        return _reply(handler, 400, {"ok": False, "error": "缺少步骤组列表"})
    groups = _sanitize_groups(raw_groups)
    generate = body.get("generate", True) is not False
    agent = _find_agent(pane) if generate and groups else ""
    res = llm.batch(pane, groups, generate=generate, agent=agent)
    return _reply(handler, 200, res)
