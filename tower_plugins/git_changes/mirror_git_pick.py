"""手选的 worktree 存一份本地 JSON：{session id: worktree 绝对路径}。

按稳定 session id 存（pane 重开 id 会变）；读失败当「没选」，写入走临时文件 + os.replace。
只有 POST 会写；GET 一律只读，删除的 worktree 在读取时静默回落，不借机改文件。
"""
import json
import os
import threading
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_app.features.web.core.mirror_docs as docs

_lock = threading.Lock()   # 只保护内存缓存，永不包住读盘/写盘
_wlock = threading.Lock()  # 读-改-写整段（set）；与 _lock 不嵌套
_CACHE = {"key": None, "value": None}  # key = (真实文件路径, mtime_ns, size)


def path():
    """路径常量调用时读环境变量：TOWER_MIRROR_GIT_PICK，缺省 .local/mirror-git-pick.json。"""
    return Path(os.environ.get("TOWER_MIRROR_GIT_PICK") or docs.main_repo() / ".local" / "mirror-git-pick.json")


def _stamp(p):
    """缓存键：真实文件路径 + mtime_ns + size；文件不存在时用空档标记。"""
    try:
        st = os.stat(p)
        return (os.path.realpath(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return (os.path.realpath(p), None, None)


def _read(p):
    """锁外读盘一次；任何失败都当「没选」，不抛异常、不创建文件。"""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str) and v.startswith("/")}


def load():
    """读全量；同一份文件未被改动时复用上次结果（mtime_ns+size+真实路径做键）。

    外部写入/删除/原子替换都会换掉缓存键，下一次读立即看见；GET 只读，不回写。
    """
    p = path()
    key = _stamp(p)
    with _lock:
        if _CACHE["key"] == key:
            return _CACHE["value"]
    value = _read(p)  # 锁外读：慢 IO 不占锁，也不会与 _lock 嵌套
    with _lock:
        if _CACHE["key"] == key:  # 并发里已经有人缓存了同一版本，以它为谁
            return _CACHE["value"]
        _CACHE.update(key=key, value=value)
    return value


def forget():
    """只给测试/写入后使用：丢掉内存里的最后一份。"""
    with _lock:
        _CACHE.update(key=None, value=None)


def get(sid):
    """该会话手选的 worktree；没选 / 存档坏了都返回空串（= 自动）。"""
    return load().get(sid or "", "") if sid else ""


def _save(cur):
    safe_save.write(path(), json.dumps(cur, ensure_ascii=False))


def _store(cur):
    _save(cur)
    with _lock:
        _CACHE.update(key=_stamp(path()), value=cur)


def set(sid, wt):
    """记下 / 清空（wt 空）一个会话的手选；返回保存后的整份。

    整段读-改-写用 _wlock 串行（不与 _lock 嵌套），仍走临时文件 + os.replace 原子写。
    """
    if not sid:
        return load()
    with _wlock:
        cur = dict(load())
        if wt:
            cur[sid] = wt
        else:
            cur.pop(sid, None)
        _store(cur)
        return cur
