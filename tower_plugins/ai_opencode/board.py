#!/usr/bin/env python3
"""board_status_opencode.py — OpenCode session.idle 入口：最后一条助手文本 + 会话花费 -> board-status。"""
import json, re, sqlite3, sys, time
from contextlib import closing

import board_status as bs
from tower_app.features.web.core import fail_log


def opencode_snapshot(sid):
    """复用只读适配器；逐消息费用合计为会话费用，不把最后一条费用当累计值。"""
    import tower_plugins.ai_opencode.records as oc
    db, signature = oc._signature()
    try:
        rows, parts = oc._read(db.resolve(), signature, sid, -1)
    except oc._Unavailable:
        return {}
    result, costs = {}, []
    for mid, _, raw in reversed(rows):
        info = oc._object(raw)
        if info.get("role") != "assistant":
            continue
        cost = info.get("cost")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            costs.append(cost)
        if result.get("text"):
            continue
        text = "\n".join(p["text"] for _, p in parts.get(mid, []) if p.get("type") == "text"
                         and not p.get("synthetic") and not p.get("ignored") and isinstance(p.get("text"), str)).strip()
        if text:
            result.update(text=text, cwd=(info.get("path") or {}).get("cwd", ""))
    if costs:
        result["cost_usd"] = sum(costs)
    return result


def opencode_session_cost(sid):
    """只读单行累计费用；旧版数据库或缺少会话时交给消息合计兜底。"""
    try:
        import tower_plugins.ai_opencode.records as oc
        db, _ = oc._signature()
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)) as conn:
            conn.execute("BEGIN")
            row = conn.execute("SELECT cost FROM session WHERE id=?", (sid,)).fetchone()
        cost = row[0] if row else None
        return cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None
    except Exception:
        fail_log.note()
        return None


def from_opencode():
    ev = json.loads(sys.stdin.read())
    sid = ev["session_id"]
    if not isinstance(sid, str) or not re.fullmatch(r"ses_[A-Za-z0-9_]+", sid):
        return
    text = (ev.get("text") or "").strip()
    cost = ev.get("cost_usd")
    if not isinstance(cost, (int, float)) or isinstance(cost, bool):
        cost = opencode_session_cost(sid)
    snapshot = opencode_snapshot(sid) if not text or cost is None else {}
    text = text or snapshot.get("text", "")
    if not text:
        return
    d = bs.status_dir()
    try:
        st = {**bs.blank(), **json.loads((d / f"{sid}.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        st = bs.blank()
    bs.note_text(st, text)
    bs.note_state(st, text)
    st["cost_usd"] = cost if cost is not None else snapshot.get("cost_usd", st["cost_usd"])
    if ev.get("model"):
        st["by_model"] = {ev["model"]: st["cost_usd"]}
    st.update(session_id=sid, cwd=ev.get("cwd") or snapshot.get("cwd") or st.get("cwd", ""),
              updated=time.strftime("%Y-%m-%dT%H:%M:%S"), transcript="", backend="opencode")
    bs.save(d, sid, st)
