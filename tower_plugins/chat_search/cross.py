"""cross.py — 跨活跃与停放会话的纯本地聊天内容检索，复用 search._load_index 与脱敏遮码。"""
import os
import re
import threading
import time
import uuid

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core import mirror_features
from tower_app.features.web.core.mirror_mask import display, mask
from tower_plugins.chat_search import search

PER_SESSION_CAP = 3
DEFAULT_LIMIT = 60
MAX_LIMIT = 120
PARK_CACHE_MAX = 128
SNIP_BEFORE = 28
SNIP_AFTER = 64

_PARK_LOCK = threading.Lock()
_PARK_CACHE = {}  # (path, mtime_ns, size) -> (title, company, task_id, created, text, low)


def _collapse(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _snippet(text, tokens):
    """围绕最靠前的命中词截取单行上下文摘录（摘要口径走 mask 遮账密）。"""
    clean = _collapse(mask(text))
    if not clean:
        return ""
    low = clean.lower()
    pos = -1
    for tok in tokens:
        idx = low.find(tok)
        if idx >= 0 and (pos < 0 or idx < pos):
            pos = idx
    if pos < 0:
        return clean[: SNIP_BEFORE + SNIP_AFTER] + ("…" if len(clean) > SNIP_BEFORE + SNIP_AFTER else "")
    start = max(0, pos - SNIP_BEFORE)
    end = min(len(clean), pos + SNIP_AFTER)
    head = "…" if start > 0 else ""
    tail = "…" if end < len(clean) else ""
    return head + clean[start:end] + tail


def _park_store():
    if not mirror_features.enabled("parking"):
        return None
    try:
        from tower_plugins.parking import park_store
        return park_store
    except Exception:
        return None


def _short_stamp(raw):
    s = str(raw or "").strip()
    if len(s) >= 16 and "T" in s:
        return s[5:10] + " " + s[11:16]
    return s[:16]


def _load_park_entry(store, row):
    pid = str(row.get("id") or "").strip()
    if not pid:
        return None
    try:
        path = store.record_dir(pid) / store.DOC_NAME
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _PARK_LOCK:
        hit = _PARK_CACHE.get(key)
        if hit is not None:
            return hit
    try:
        meta, body, _ = store.load(pid)
    except Exception:
        return None
    task = meta.get("task") if isinstance(meta.get("task"), dict) else {}
    title = display(str(task.get("title") or meta.get("title") or "").strip()) or "（无标题停放会话）"
    company = display(str(task.get("company") or "").strip())
    task_id = task.get("id")
    created = _short_stamp(meta.get("created") or row.get("created"))
    body_clean = display(str(body or ""))
    full_text = f"{title}\n{company}\n{body_clean}" if company else f"{title}\n{body_clean}"
    val = (title, company, task_id, created, body_clean, full_text.lower())
    with _PARK_LOCK:
        if len(_PARK_CACHE) >= PARK_CACHE_MAX:
            _PARK_CACHE.pop(next(iter(_PARK_CACHE)))
        _PARK_CACHE[key] = val
    return val


def _search_live(tokens, role_scope):
    try:
        try:
            groups = sess.sessions(stale_ok=True)
        except TypeError:
            groups = sess.sessions()
    except Exception:
        return []
    hits = []
    for _, rows in groups or []:
        for row in rows or []:
            pane_id = str(row.get("id") or "").strip()
            if not pane_id:
                continue
            indexed = search._load_index(row)
            if not indexed:
                continue
            title = display(str(row.get("title") or row.get("name") or pane_id).strip())
            company = display(str(row.get("company") or "").strip())
            task_id = row.get("task_id") if row.get("task_id") is not None else row.get("num")
            sess_hits = []
            for entry in reversed(indexed):
                bid, role, ts = entry[0], entry[1], entry[2]
                raw_text = entry[4] if len(entry) >= 6 else entry[-1]
                low = entry[-1]
                if not search._role_matches(role, role_scope):
                    continue
                if all(tok in low for tok in tokens):
                    sess_hits.append({
                        "kind": "live",
                        "pane": pane_id,
                        "task_id": task_id,
                        "title": title,
                        "company": company,
                        "role": role,
                        "time": ts,
                        "bid": bid,
                        "snippet": _snippet(raw_text, tokens),
                    })
                    if len(sess_hits) >= PER_SESSION_CAP:
                        break
            hits.extend(sess_hits)
    return hits


def _search_parked(tokens):
    store = _park_store()
    if store is None:
        return []
    try:
        rows = store.list_all() or []
    except Exception:
        return []
    # 最近停放的优先
    rows = sorted(rows, key=lambda r: str(r.get("created") or ""), reverse=True)
    hits = []
    for row in rows:
        pid = str(row.get("id") or "").strip()
        if not pid:
            continue
        entry = _load_park_entry(store, row)
        if not entry:
            continue
        title, company, task_id, created, body_clean, low = entry
        if all(tok in low for tok in tokens):
            hits.append({
                "kind": "park",
                "park_id": pid,
                "task_id": task_id,
                "title": title,
                "company": company,
                "role": "park",
                "time": created,
                "snippet": _snippet(body_clean or title, tokens),
            })
    return hits


def query_all(q, scope="all", role="all", limit=DEFAULT_LIMIT):
    """跨活跃与停放会话检索聊天内容 -> dict(ok, total, live_total, park_total, hits, truncated)。"""
    run_id = uuid.uuid4().hex[:8]
    q_clean = re.sub(r"\s+", " ", str(q or "")).strip()[: search.MAX_QUERY_LEN]
    if not q_clean:
        return {"ok": True, "total": 0, "live_total": 0, "park_total": 0, "hits": [], "truncated": False}
    scope = scope if scope in ("all", "live", "park") else "all"
    role = role if role in ("all", "me", "ai") else "all"
    try:
        lim = max(1, min(int(limit), MAX_LIMIT))
    except (TypeError, ValueError):
        lim = DEFAULT_LIMIT
    tokens = [tok.lower() for tok in q_clean.split(" ") if tok]
    if not tokens:
        return {"ok": True, "total": 0, "live_total": 0, "park_total": 0, "hits": [], "truncated": False}

    t0 = time.monotonic()
    live_hits = _search_live(tokens, role) if scope in ("all", "live") else []
    park_hits = _search_parked(tokens) if (scope in ("all", "park") and role == "all") else []
    combined = live_hits + park_hits
    total = len(combined)
    truncated = total > lim
    dt = int((time.monotonic() - t0) * 1000)
    search._log(
        run_id,
        "query_all",
        f"qlen={len(q_clean)} scope={scope} role={role} live={len(live_hits)} park={len(park_hits)} ms={dt}",
    )
    return {
        "ok": True,
        "total": total,
        "live_total": len(live_hits),
        "park_total": len(park_hits),
        "hits": combined[:lim],
        "truncated": truncated,
    }
