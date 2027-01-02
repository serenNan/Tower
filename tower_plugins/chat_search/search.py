"""search.py — 纯本地会话全历史全文检索：复用 Tower 原生历史读取与脱敏遮码，零模型消耗。"""
import os
import re
import threading
import time
import uuid
from pathlib import Path

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.chat import mirror_branch, mirror_history, mirror_img, mirror_question_marks, mirror_tools_html
from tower_app.features.web.chat.mirror_transcript_parse import _parse
from tower_app.features.web.core.mirror_transcript import _tail_lines

ROOT = Path(__file__).resolve().parents[2]
LOG_MAX_BYTES = 512 * 1024
MAX_READ_BYTES = 24 * 1024 * 1024
MAX_HITS = 200
CACHE_MAX_FILES = 64
MAX_QUERY_LEN = 120

_LOG_LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()
_PARSED_CACHE = {}  # (path, agent, mtime_ns, size, rev) -> [(id, role, stamp, folded, text, text_low)]


def _log_path():
    raw = os.getenv("TOWER_CHAT_SEARCH_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/chat-search.log"


def _safe_val(val):
    return re.sub(r"[\r\n\t\s]+", "_", str(val or "").strip())[:64] or "-"


def _log(run_id, step, detail=""):
    path = _log_path()
    with _LOG_LOCK:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
                path.write_bytes(path.read_bytes()[-LOG_MAX_BYTES // 2 :])
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            line = f"{ts} | run={run_id} | step={step}" + (f" | {detail}" if detail else "") + "\n"
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass


def _find_pane(pane_id):
    if not pane_id:
        return None
    try:
        try:
            groups = sess.sessions(stale_ok=True)
        except TypeError:
            groups = sess.sessions()
        for _, items in groups or []:
            for row in items or []:
                if row.get("id") == pane_id:
                    return row
    except Exception:
        return None
    return None


def _tool_searchable_text(tools):
    """提取工具组可搜索文本（全部过脱敏遮码，敏感命令不纳入输出正文）。"""
    parts = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        arg = str(t.get("arg") or "")
        desc = str(t.get("desc") or "")
        kind = str(t.get("kind") or "")
        diff_file = str((t.get("diff") or {}).get("file") or "") if isinstance(t.get("diff"), dict) else ""
        for piece in (desc, arg, diff_file):
            if piece:
                parts.append(display(piece))
        if mirror_tools_html.PRIVATE_CMD.search(arg):
            continue
        out = t.get("out")
        if isinstance(out, dict) and kind != "read":
            sample = (out.get("head") or [])[:12] + (out.get("tail") or [])[-12:]
            for ln in sample:
                if ln:
                    parts.append(display(str(ln)))
    return "\n".join(parts)


def _index_items(items, pane):
    out = []
    for m in items or []:
        if not isinstance(m, (list, tuple)) or len(m) < 3:
            continue
        role = m[0]
        if role not in ("me", "ai", "peer", "tools", "bg"):
            continue
        if role == "tools":
            bid = mirror_img.bid(m[0], m[2], m[3] if len(m) > 3 else "")
            text = _tool_searchable_text(m[1] if isinstance(m[1], list) else [])
            ts = sess._stamp(m[3] if len(m) > 3 else "")
            folded = True
        else:
            bid = mirror_question_marks.item_id(m, pane)
            text = display(str(m[2] or ""))
            ts = sess._stamp(m[3] if len(m) > 3 else "")
            folded = role == "bg"
        if not bid or not text:
            continue
        out.append((bid, role, ts, folded, text, text.lower()))
    return out


def _load_index(pane):
    path = sess.transcript_path(pane)
    if not path:
        return []
    cache_key = None
    try:
        if isinstance(path, str) and not mirror_history._apart(path):
            st = os.stat(path)
            cache_key = (path, pane.get("agent") or "", st.st_mtime_ns, st.st_size, mirror_branch.REVISION)
            with _CACHE_LOCK:
                hit = _PARSED_CACHE.get(cache_key)
                if hit is not None:
                    return hit
        if mirror_history._apart(path):
            items = sess._messages(path, 5000, False) or []
        else:
            src = mirror_history._chain(path)
            if src is None:
                return []
            read_sz = min(max(mirror_history._size(src), sess.TAIL), MAX_READ_BYTES)
            lines, whole = _tail_lines(src, read_sz)
            items = _parse(lines, False, whole, tools=True)
    except (OSError, TypeError, ValueError):
        return []

    indexed = _index_items(items, pane)
    if cache_key is not None:
        with _CACHE_LOCK:
            if len(_PARSED_CACHE) >= CACHE_MAX_FILES:
                _PARSED_CACHE.pop(next(iter(_PARSED_CACHE)))
            _PARSED_CACHE[cache_key] = indexed
    return indexed


def _role_matches(role, scope):
    if scope == "me":
        return role == "me"
    if scope == "ai":
        return role in ("ai", "tools", "bg")
    return True


def query(pane_id, q, scope="all"):
    """全文检索指定会话历史 -> dict(ok, total, hits, truncated)。"""
    run_id = uuid.uuid4().hex[:8]
    q_clean = re.sub(r"\s+", " ", str(q or "")).strip()[:MAX_QUERY_LEN]
    if not q_clean:
        return {"ok": True, "total": 0, "hits": [], "truncated": False}
    scope = scope if scope in ("all", "me", "ai") else "all"
    tokens = [tok.lower() for tok in q_clean.split(" ") if tok]
    if not tokens:
        return {"ok": True, "total": 0, "hits": [], "truncated": False}

    t0 = time.monotonic()
    pane = _find_pane(pane_id)
    if not pane:
        _log(run_id, "miss", f"pane={_safe_val(pane_id)}")
        return {"ok": True, "total": 0, "hits": [], "truncated": False}

    indexed = _load_index(pane)
    matched = []
    for entry in indexed:
        bid, role, ts, folded = entry[0], entry[1], entry[2], entry[3]
        low = entry[-1]
        if not _role_matches(role, scope):
            continue
        if all(tok in low for tok in tokens):
            matched.append({"id": bid, "role": role, "time": ts, "folded": folded})

    total = len(matched)
    truncated = total > MAX_HITS
    hits = matched[-MAX_HITS:] if truncated else matched
    dt = int((time.monotonic() - t0) * 1000)
    _log(run_id, "query", f"pane={_safe_val(pane_id)} qlen={len(q_clean)} scope={scope} total={total} ms={dt}")
    return {"ok": True, "total": total, "hits": hits, "truncated": truncated}
