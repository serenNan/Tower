"""mirror_msgcache.py — 对话解析结果缓存和后台预热：transcript 没变（路径+mtime+size+调用参数都一样）就不重新解析，
切会话、翻页、轮询都命中；点会话前先把最近动过的其他会话解析好，点过去就是命中。"""
import os, threading, time
from concurrent.futures import Future

_MC = {}  # (源签名…, *参数) -> 解析结果；源签名见 _stamp()
_MC_N = 24
_INFLIGHT = {}
_LOCK = threading.Lock()
_WARM = [0.0]


def _ident(path):
    """源的身份：段落链用链尾路径（同一会话各版本共用一个身份，旧版本才好淘汰），文件就是路径本身。"""
    return path[-1].path if hasattr(path, "stamp") and len(path) else str(path)


def _stamp(path):
    """缓存键的源部分：普通路径用 (路径, mtime_ns, size)，段落链用各段 (path,start,end,mtime_ns) 元组的元组 +
    段数，避免用 list/对象的 repr 拼字符串（同样内容不同顺序拼出来不一样）。"""
    if hasattr(path, "stamp"):
        return (tuple((s.path, s.start, s.end, s.mtime_ns or 0) for s in path), len(path))
    st = os.stat(path)
    return (str(path), st.st_mtime_ns, st.st_size)


def get(path, args, build):
    """源没变返回缓存，否则 build() 解析并缓存（同一源的旧版本顺手丢掉，总数不超过 _MC_N）；
    读不到文件或 build 返回 None 时返回 None。path 可以是文件路径或段落链。"""
    try:
        stamp = _stamp(path)
    except OSError:
        return None
    key = (_ident(path), *stamp, *args)
    with _LOCK:
        hit = _MC.pop(key, None)
        if hit is not None:
            _MC[key] = hit  # 最近用过的放最后
            return hit
        pending = _INFLIGHT.get(key)
        owner = pending is None
        if owner:
            pending = _INFLIGHT[key] = Future()
    if not owner:
        return pending.result()  # 等待同键构建，不持全局锁。
    try:
        out = build()
        if out is not None:
            with _LOCK:
                ident = _ident(path)
                for k in [k for k in _MC if k[0] == ident and k[:-len(args)] != key[:-len(args)]]:
                    del _MC[k]
                while len(_MC) >= _MC_N:
                    del _MC[next(iter(_MC))]
                _MC[key] = out
    except BaseException as error:
        pending.set_exception(error)
        raise
    else:
        pending.set_result(out)
        return out
    finally:
        with _LOCK:
            _INFLIGHT.pop(key, None)


def warm(groups, skip, find, load, gap=20):
    """后台把最近动过的其他会话的对话解析好（load(path)）。gap 秒内最多起一轮；先等 1 秒、逐个间隔 0.25 秒，别跟用户这次请求抢 CPU。"""
    now = time.monotonic()
    if now - _WARM[0] < gap:
        return
    _WARM[0] = now
    ps = [p for _, g in groups or [] for p in g if p["id"] != skip]

    def run():
        time.sleep(1.0)
        mt = []
        for p in ps:
            try:
                path = find(p)
                mt.append((os.stat(path).st_mtime, path))
            except (OSError, TypeError):
                pass
        for _, path in sorted(mt, reverse=True)[:16]:
            load(path)
            time.sleep(0.25)

    threading.Thread(target=run, daemon=True).start()
