"""OpenCode 会话里的派活证据：只读 opencode.db 的 bash 工具 part；按 session 增量取，数据库没变就不查。"""
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import closing

import tower_app.features.sessions.runtimes.mirror_codex_proofs as base
import tower_plugins.ai_opencode.records as oc

TTL, OVERLAP_MS, LIMIT = 2.5, 5000, 64
_CACHE, _LOCK = OrderedDict(), threading.Lock()
SQL = "SELECT id,time_updated,data FROM part WHERE session_id=? AND time_updated>? AND data LIKE '%agent_started%'"


def _rows(db, sid, since):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as c:
        c.execute("PRAGMA query_only=ON")
        return c.execute(SQL, (sid, since)).fetchall()


def _proofs(rows, names):
    out = {}
    for pid, _, raw in rows:
        part = oc._object(raw)
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        inp = state.get("input") if isinstance(state.get("input"), dict) else {}
        if part.get("tool") != "bash" or state.get("status") != "completed":
            continue
        started = names(inp.get("command"))
        if started:
            out[pid] = list(base.started(state.get("output"), started))
    return out


def read(source, names):
    """source 形如 opencode:ses_xxx（mirror_opencode.source 的返回）。读不到返回已有证据，不抛错。"""
    sid = oc._sid(source)
    if not sid:
        return []
    db, sig = oc._signature()
    now = time.monotonic()
    with _LOCK:
        state = _CACHE.get(sid) or dict(at=0, sig=None, since=0, parts={})
        if state["sig"] != sig and now - state["at"] >= TTL:
            state["at"] = now  # 失败也记，避免数据库缺失时每次请求都重试
            try:
                state["parts"].update(_proofs(_rows(db, sid, state["since"]), names))
                state["since"], state["sig"] = int(time.time() * 1000) - OVERLAP_MS, sig
            except (sqlite3.Error, OSError):
                pass
        _CACHE[sid] = state
        _CACHE.move_to_end(sid)
        while len(_CACHE) > LIMIT:
            _CACHE.popitem(last=False)
        return [agent for agents in state["parts"].values() for agent in agents]
