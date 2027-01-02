"""待办与提醒元数据的唯一事务入口：独立锁、原子替换、原始字节缓存。"""
import copy, fcntl, json, os, threading
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_app.features.web.core.mirror_docs as docs

_LOCK = threading.RLock()
_CACHE = {}


def path():
    return Path(os.environ.get("TOWER_TODO_FILE") or docs.main_repo() / ".local" / "待办事项.md")


def state_path():
    return Path(os.environ.get("TOWER_REMIND_STATE") or path().with_suffix(".reminders.json"))


def _stamp(p):
    try:
        st = p.stat()
        return st.st_mtime_ns, st.st_size
    except FileNotFoundError:
        return None


def _read(p):
    try:
        return p.read_bytes()
    except FileNotFoundError:
        return b""


def _load():
    p, s = path(), state_path()
    key = (str(p), _stamp(p), str(s), _stamp(s))
    if key not in _CACHE:
        raw = _read(p)
        try:
            meta = json.loads(_read(s))
            if not isinstance(meta, list) or any(not isinstance(x, dict) for x in meta):
                meta = []
        except ValueError:
            meta = []
        _CACHE.clear()
        _CACHE[key] = raw, meta
    raw, meta = _CACHE[key]
    return raw, copy.deepcopy(meta)


def transact(fn):
    """fn(raw, metadata) -> (raw, metadata, result)，锁内读改写，两端共用。"""
    with _LOCK:
        lock = path().with_suffix(".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            raw, meta = _load()
            old_meta = copy.deepcopy(meta)
            new, meta, result = fn(raw, meta)
            if new != raw:
                safe_save.write(path(), new)
            if meta != old_meta:
                safe_save.write(state_path(), json.dumps(meta, ensure_ascii=False).encode())
            if new != raw or meta != old_meta:
                _CACHE.clear()
            return result


def clear_cache():
    with _LOCK:
        _CACHE.clear()


def lines():
    return transact(lambda raw, meta: (raw, meta, raw.decode("utf-8").splitlines()))
