"""Git 子进程闸：全局并发 4、同 worktree 串行 1、排队上限 8（满了跳过本轮并记日志）。

只影响「要不要跑」，不改变命令本身。"""
import contextlib
import threading

GLOBAL_LIMIT, QUEUE_LIMIT = 4, 8
_sem = threading.BoundedSemaphore(GLOBAL_LIMIT)
_lock = threading.Lock()
_local = threading.local()
_wt_locks = {}
_log = []
_state = {"queued": 0, "skipped": 0, "active": 0, "owner": None}


def _note(kind, root, detail):
    _state["skipped"] += kind == "skip"
    _log.append((kind, root, detail))
    del _log[:-64]


def holder():
    """当前是否已在某个闸内（避免同一线程套娃等待自己的 worktree 锁而自锁）。"""
    return getattr(_local, "inside", False)


def stats():
    """-> {queued, skipped, active, limit, queue_limit}。"""
    with _lock:
        return {**_state, "limit": GLOBAL_LIMIT, "queue_limit": QUEUE_LIMIT}


def log():
    with _lock:
        return list(_log)


def reset():
    """测试用：清空日志与计数。"""
    with _lock:
        _state.update(queued=0, skipped=0, active=0, owner=None)
        del _log[:]


@contextlib.contextmanager
def slot(root=None, blocking=True):
    """占一个全局槽（+ root 的 worktree 锁）；blocking=False 无法立刻取槽时 yield None（本轮跳过）。"""
    if holder():
        yield True
        return
    with _lock:
        skipped = not blocking and _state["queued"] >= QUEUE_LIMIT
        if not skipped:
            _state["queued"] += 1
    if skipped:
        with _lock:
            _note("skip", root or "", "queue full")
        yield None
        return
    acquired = wt_acquired = False
    wt = None
    try:
        if root:  # 先拿 worktree 锁再取全局槽：同仓排队的请求不占全局槽，饿不死别的仓库
            with _lock:
                wt = _wt_locks.setdefault(root, threading.Lock())
            wt_acquired = wt.acquire(blocking=blocking)
        acquired = (wt is None or wt_acquired) and _sem.acquire(blocking=blocking)
        if not acquired:
            with _lock:
                _note("skip", root or "", "slot busy")
            yield None
            return
        with _lock:
            _state["queued"] -= 1
            _state["active"] += 1
            _state["owner"] = threading.get_ident()
        _local.inside = True
        yield True
    finally:
        if holder():
            _local.inside = False
            with _lock:
                _state["active"] -= 1
                if _state["owner"] == threading.get_ident():
                    _state["owner"] = None
        else:
            with _lock:
                _state["queued"] -= 1
        if wt_acquired:
            wt.release()
        if acquired:
            _sem.release()
