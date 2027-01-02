"""Git cwd/锁缓存的有界 LRU；锁有借用者（含等待者）时不淘汰。"""
import threading
from contextlib import contextmanager

LRU = 256
_USERS = {}


def touch(cache, key):
    """调用方持缓存 guard；命中移到最近位置（兼容普通 dict）。"""
    hit = cache.pop(key, None)
    if hit is not None:
        cache[key] = hit
    return hit


def put(cache, key, value, guard):
    with guard:
        cache.pop(key, None)
        cache[key] = value
        trim(cache)


def trim(cache, protected=None):
    """调用方持 guard。忙锁允许临时超额，借用结束即收缩。"""
    for key in list(cache):
        if len(cache) <= LRU:
            break
        if protected is None or not protected(key, cache[key]):
            cache.pop(key)


@contextmanager
def lease(cache, key, guard, refreshing):
    with guard:
        lock = touch(cache, key)
        if lock is None:
            lock = cache[key] = threading.Lock()
        _USERS[lock] = _USERS.get(lock, 0) + 1
        busy = lambda k, v: v.locked() or v in _USERS or k in refreshing
        trim(cache, busy)
    try:
        yield lock
    finally:
        with guard:
            _USERS[lock] -= 1
            if not _USERS[lock]:
                del _USERS[lock]
            trim(cache, busy)
