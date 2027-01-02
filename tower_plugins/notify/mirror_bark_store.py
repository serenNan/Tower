"""会话通知开关按通道独立存储、加锁、原子替换；手机默认关、桌面默认开，文件只记和默认相反的 pane。"""
import fcntl, json, os, threading
from contextlib import contextmanager
from pathlib import Path

from tower_app.features.web.core import mirror_docs as docs, safe_save

_LOCK = threading.Lock()
_MEM = {"path": None, "data": None, "sig": None}
_DESKTOP_MEM = _MEM.copy()
_CACHES = {"bark": _MEM, "desktop": _DESKTOP_MEM}
_CHANGED = {"bark": True, "desktop": False}  # 文件里认的值；桌面旧文件里的 true 等于默认，直接忽略


def path(channel="bark"):
    if channel not in _CACHES:
        raise ValueError("unknown notification channel")
    return Path(os.environ.get(f"TOWER_{channel.upper()}_PANES") or docs.main_repo() / ".local" / f"{channel}-panes.json")


def _sig(p):
    """文件指纹：不存在/读不了给 None（当成变了，下次老实读盘）。"""
    try:
        st = p.stat()
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _read(channel, *, strict=False):
    p, value = path(channel), _CHANGED[channel]
    try:
        d = json.loads(p.read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        if strict:
            raise
        return {}
    if strict and not isinstance(d, dict):
        raise ValueError('通知开关格式错误')
    return {k: value for k, v in d.items() if v is value} if isinstance(d, dict) else {}


def enabled():
    """-> 开了手机 Bark 的 pane id 列表。"""
    return _changed("bark")


def muted():
    """-> 关了电脑桌面通知的 pane id 列表。"""
    return _changed("desktop")


def _changed(channel):
    """内存快照；换路径或磁盘指纹变了才重读。"""
    p = path(channel)
    cache = _CACHES[channel]
    with _LOCK:
        sig = _sig(p)
        if cache["path"] != p or cache.get("sig") != sig:
            cache.update(path=p, data=_read(channel), sig=sig)
        return sorted(cache["data"])


@contextmanager
def _locked(channel):
    p = path(channel)
    lock = p.with_suffix(".lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, lock.open("a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        yield p, _CACHES[channel]


def move_pane(old_pane, new_pane, channel):
    with _locked(channel) as (target, cache):
        cache.update(path=None, data=None, sig=None)
        data = _read(channel, strict=True)
        if old_pane not in data or old_pane == new_pane:
            return 'already' if new_pane in data else 'not_applicable'
        del data[old_pane]
        data[new_pane] = _CHANGED[channel]
        safe_save.write(target, json.dumps(data, ensure_ascii=False).encode())
        return 'moved'


def set_pane(pane, on, channel="bark"):
    with _locked(channel) as (p, cache):
        data = _read(channel)
        if on is _CHANGED[channel]:
            data[pane] = on
        else:
            data.pop(pane, None)
        safe_save.write(p, json.dumps(data, ensure_ascii=False).encode())
        cache.update(path=p, data=data, sig=_sig(p))
        return sorted(data)
