"""mirror_opencode_question.py — OpenCode 会话的 question 提问：只读 SQLite 取当前未答的那道题。

Claude 把 AskUserQuestion 记在 transcript JSONL 里（见 mirror_askq），OpenCode 记在
SQLite 的 part 表：data.tool == "question"，data.state.input.questions 结构与 Claude 同形，
状态用 data.state.status——running 表示等答，completed 已答，error 失败。

这里只做取数与形状转换，输出 {"id","q","header","opts","multi"?,"qs"?} 便于 mirror_approve
拼成与 Claude 相同的卡片。不写库、不联网、不读凭据；任何异常一律返回 None，由调用方按未知处理。
"""
import json, sqlite3
from contextlib import closing
from pathlib import Path

from tower_app.features.web.core import fail_log
import tower_plugins.ai_opencode.records as oc

PENDING = "running"


def _connect():
    db = oc._root("data") / "opencode.db"
    if not db.is_file():
        return None
    return sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)


def _rows(c, sid):
    return c.execute(
        "SELECT id,data FROM part WHERE session_id=? AND json_valid(data) "
        "AND json_extract(data,'$.tool')='question' ORDER BY COALESCE(time_updated, time_created) DESC, id DESC LIMIT 8",
        (sid,)).fetchall()


def _questions(raw):
    """part.data -> 题目列表；结构不合规返回 None（不许把半截数据当题）。"""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    state = data.get("state") if isinstance(data, dict) else None
    inp = state.get("input") if isinstance(state, dict) else None
    qs = inp.get("questions") if isinstance(inp, dict) else None
    if not isinstance(qs, list) or not qs:
        return None
    out = []
    for q in qs:
        if not isinstance(q, dict) or not isinstance(q.get("question"), str) or not q["question"].strip():
            return None
        opts = q.get("options")
        if not isinstance(opts, list) or not opts:
            return None
        clean = []
        for o in opts:
            if not isinstance(o, dict) or not isinstance(o.get("label"), str) or not o["label"].strip():
                return None
            item = {"label": o["label"]}
            if isinstance(o.get("description"), str) and o["description"]:
                item["description"] = o["description"]
            clean.append(item)
        out.append({"q": q["question"], "header": q.get("header") if isinstance(q.get("header"), str) else "",
                    "opts": clean, "multi": q.get("multiSelect") is True})
    return out


def _card(qid, qs):
    """题目列表 -> 与 Claude 同形的卡片数据（选项从 1 起编号）。"""
    def opts(q):
        return [{"n": i, "t": o["label"], "no": False, **({"d": o["description"]} if o.get("description") else {})}
                for i, o in enumerate(q["opts"], 1)]

    first = qs[0]
    card = {"id": qid, "q": first["q"], "header": first["header"], "opts": opts(first)}
    if first["multi"]:
        card["multi"] = True
    if len(qs) > 1:
        card["qs"] = [{"q": q["q"], "header": q["header"], "opts": opts(q), "multi": q["multi"]} for q in qs]
        card["cur"] = 0
    return card


def pending(sid):
    """sid -> 当前未答的 question 卡片数据；没有未答、数据坏了、读不到都返回 None。"""
    if not isinstance(sid, str) or not oc.SID.fullmatch(sid):
        return None
    try:
        conn = _connect()
        if conn is None:
            return None
        with closing(conn) as c:
            c.execute("PRAGMA query_only=ON")
            rows = _rows(c, sid)
    except (sqlite3.Error, OSError, ValueError):
        fail_log.note()
        return None
    # 只看最新那一次 question 调用（实测：一次调用多道题也只有一个 part）。
    # 最新一条已答完就返回空，不往更早的调用里翻——翻到的是历史题，会把旧题画成当前题。
    if not rows:
        return None
    qid, raw = rows[0]
    try:
        state = (json.loads(raw) or {}).get("state") or {}
    except (TypeError, ValueError, AttributeError):
        return None
    if state.get("status") != PENDING:
        return None
    qs = _questions(raw)
    return _card(qid, qs) if qs else None


def answered(qid):
    """part id -> 该问题是否已不再等答（completed/error/查不到都算结束）。读不到返回 None（未知）。"""
    if not isinstance(qid, str) or not qid:
        return None
    try:
        conn = _connect()
        if conn is None:
            return None
        with closing(conn) as c:
            c.execute("PRAGMA query_only=ON")
            row = c.execute("SELECT data FROM part WHERE id=?", (qid,)).fetchone()
    except (sqlite3.Error, OSError, ValueError):
        fail_log.note()
        return None
    if not row:
        return None
    try:
        state = (json.loads(row[0]) or {}).get("state") or {}
    except (TypeError, ValueError, AttributeError):
        return None
    return state.get("status") != PENDING
