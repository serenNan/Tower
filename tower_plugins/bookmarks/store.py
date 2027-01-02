"""store.py — 消息书签本机持久化存储（原子写入 + 线程锁 + 预览路径隔离 + 轮转日志，零模型消耗）。"""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from tower_app.features.web.core import safe_save

ROOT = Path(__file__).resolve().parents[2]
LOG_MAX_BYTES = 512 * 1024
MAX_PER_PANE = 100
MAX_PANES = 300
MAX_SNIPPET_LEN = 120
MAX_NOTE_LEN = 24

_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()


def _log_path():
    raw = os.getenv("TOWER_BOOKMARKS_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/bookmarks.log"


def _store_path():
    raw = os.getenv("TOWER_BOOKMARKS_FILE", "").strip()
    if raw:
        return Path(raw)
    log_env = os.getenv("TOWER_BOOKMARKS_LOG", "").strip()
    if log_env:
        p = Path(log_env)
        return Path(log_env + ".store.json") if p.suffix.lower() == ".json" else p.with_suffix(".json")
    return ROOT / ".local/bookmarks.json"


def _safe_int(val):
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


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


def _read_all():
    path = _store_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_all(data):
    if len(data) > MAX_PANES:
        ordered = sorted(
            data.items(),
            key=lambda kv: max((_safe_int(x.get("ts")) for x in kv[1] if isinstance(x, dict)), default=0)
            if isinstance(kv[1], list)
            else 0,
            reverse=True,
        )[:MAX_PANES]
        data = dict(ordered)
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_save.write(path, json.dumps(data, ensure_ascii=False, indent=2), sync=False)


def _clean_text(raw, limit):
    return re.sub(r"\s+", " ", str(raw or "")).strip()[:limit]


def _normalize_items(raw_list):
    out = []
    seen = set()
    for item in raw_list or []:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()[:96]
        if not mid or mid in seen:
            continue
        seen.add(mid)
        role = str(item.get("role") or "ai").strip()
        if role not in ("me", "ai", "peer"):
            role = "ai"
        out.append(
            {
                "id": mid,
                "turn_id": str(item.get("turn_id") or "").strip()[:96],
                "role": role,
                "snippet": _clean_text(item.get("snippet"), MAX_SNIPPET_LEN),
                "note": _clean_text(item.get("note"), MAX_NOTE_LEN),
                "time": _clean_text(item.get("time"), 32),
                "ts": _safe_int(item.get("ts")),
            }
        )
        if len(out) >= MAX_PER_PANE:
            break
    return out


def list_items(pane):
    with _LOCK:
        data = _read_all()
        return _normalize_items(data.get(pane))


def toggle_item(pane, msg_id, *, turn_id="", role="ai", snippet="", time_label=""):
    run_id = uuid.uuid4().hex[:8]
    mid = str(msg_id or "").strip()[:96]
    if not pane or not mid:
        return False, []
    with _LOCK:
        data = _read_all()
        items = _normalize_items(data.get(pane))
        kept = [x for x in items if x["id"] != mid]
        if len(kept) < len(items):
            bookmarked = False
            items = kept
        else:
            bookmarked = True
            role_clean = role if role in ("me", "ai", "peer") else "ai"
            entry = {
                "id": mid,
                "turn_id": str(turn_id or (mid if role_clean == "me" else "")).strip()[:96],
                "role": role_clean,
                "snippet": _clean_text(snippet, MAX_SNIPPET_LEN),
                "note": "",
                "time": _clean_text(time_label, 32),
                "ts": int(time.time()),
            }
            items.append(entry)
            if len(items) > MAX_PER_PANE:
                items = items[-MAX_PER_PANE:]
        if items:
            data[pane] = items
        else:
            data.pop(pane, None)
        try:
            _write_all(data)
        except OSError as exc:
            _log(run_id, "err", f"pane={_safe_val(pane)} err={type(exc).__name__}")
            return None, items
    _log(run_id, "toggle", f"pane={_safe_val(pane)} on={int(bookmarked)} count={len(items)}")
    return bookmarked, items


def set_note(pane, msg_id, note):
    run_id = uuid.uuid4().hex[:8]
    mid = str(msg_id or "").strip()[:96]
    clean_note = _clean_text(note, MAX_NOTE_LEN)
    with _LOCK:
        data = _read_all()
        items = _normalize_items(data.get(pane))
        found = False
        for item in items:
            if item["id"] == mid:
                item["note"] = clean_note
                found = True
                break
        if not found:
            return False, items
        data[pane] = items
        try:
            _write_all(data)
        except OSError as exc:
            _log(run_id, "err", f"pane={_safe_val(pane)} err={type(exc).__name__}")
            return None, items
    _log(run_id, "note", f"pane={_safe_val(pane)} len={len(clean_note)}")
    return True, items
