"""mirror_codex_meta.py — rollout 段 header（首行 session_meta）的有界读取与 LRU 缓存。
session_meta 里给出：本段 session_id、history_mode、history_base、以及本段首条 ordinal（分页段的起点）。
"""
import json
import os
import threading

HEAD = 256 * 1024  # header 有界读取：session_meta 是首行，实测 ~23KB
META_N = 512  # header 缓存条数（LRU）；一次会话通常只碰几条
_META, _META_LOCK = {}, threading.Lock()  # path -> (stat 签名, meta or None)


def stat(path):
    """-> (mtime_ns, size, ino)；读不到返回 None。"""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def meta(path):
    """-> {'sid','mode','base','start'} 或 None；按 stat 签名缓存，读不到返回 None。"""
    sig = stat(path)
    if sig is None:
        return None
    with _META_LOCK:
        hit = _META.get(path)
        if hit and hit[0] == sig:
            return hit[1]
    out = read_meta(path)
    with _META_LOCK:
        _META.pop(path, None)
        while len(_META) >= META_N:
            _META.pop(next(iter(_META)), None)  # 先淘汰最旧的，不清空整张表（清了会反复重读 header）
        _META[path] = (sig, out)
    return out


def read_meta(path):
    try:
        with open(path, 'rb') as f:
            head = f.read(HEAD)
    except OSError:
        return None
    for line in head.split(b'\n')[:4]:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        pl = o.get('payload') if isinstance(o.get('payload'), dict) else {}
        sid = pl.get('session_id') or pl.get('id')
        if not isinstance(sid, str) or not sid or o.get('type') != 'session_meta':
            continue
        base = pl.get('history_base') if isinstance(pl.get('history_base'), dict) else None
        start = o.get('ordinal')
        return dict(sid=sid, mode=pl.get('history_mode'), base=base, start=start if isinstance(start, int) else None)
    return None
