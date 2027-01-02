"""归属事件的有界增量索引：只认成功创建记录，按身份 + 进度做增量，不存原文。

缓存键是转录路径，值是（mtime_ns, size）+ 已读字节进度 + 过滤后的归属事件。
GET 路径只做 stat：有旧结果先给旧结果并后台续建，从没建过才返回 None（等价"索引中"）。
单个后台线程串行建索引：多线程同时读几 MB 尾部会互抢 GIL，把面板拖慢。
"""
import os
import threading
import time
from concurrent.futures import Future

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_task_scope_budget as budget
import tower_plugins.git_changes.mirror_git_task_scope_read as _read
import tower_plugins.git_changes.mirror_git_worktree_add as add

MAX_ENTRIES = 512           # 条目数兜底（只防字典自身开销，不是主预算）
MAX_EVENTS = 32             # 单条转录最多保留的归属事件
PENDING_CAP = 256 * 1024    # 单条：未配对创建调用原文的保留上限（字节）
LIGHT_BUDGET = 4 * 1024 * 1024    # 轻量索引内容预算（UTF-8 字节，非进程 RSS）
PENDING_BUDGET = 1024 * 1024      # 未配对原文的独立内容预算
GIVEUP_CAP = budget.GIVEUP_CAP    # 拒写标记上限（转发，便于测试与调参）
COLD_CAP = 8 * 1024 * 1024  # 冷定位最多回看的字节
TTL = 60

_INDEX, _INFLIGHT, _LOCK = {}, {}, threading.Lock()
_GIVEUP = {}                # path -> key：单条超预算被拒写时的标记（有界）
_QUEUE, _WORKER = [], None


def reset_cache():
    with _LOCK:
        _INDEX.clear()
        _INFLIGHT.clear()
        _QUEUE.clear()
        _GIVEUP.clear()


def cached(path):
    """只看索引：有旧结果先给旧结果并在后台续建；从未建过才给 None（不读盘、不等待）。

    执行者会话在跑时转录每几秒长一截，若按"key 一变就算没命中"处理，面板会在
    「已识别／索引中」之间反复抖；旧结果不会更差，续建完下一轮替换。
    """
    target = os.fspath(path)
    with _LOCK:
        hit = _INDEX.get(target)
        fresh = bool(hit) and hit["key"] == _stamp(target) and time.monotonic() - hit["at"] < TTL
        inflight = _INFLIGHT.get(target) is not None
    if fresh:
        return list(hit["events"])
    _warm(target)
    if hit is not None:
        return list(hit["events"])
    return [] if inflight else None


def _warm(target):
    """排队后台建/续建；GET 路径只到这儿，绝不同步扫转录，也不并发扫。"""
    global _WORKER
    with _LOCK:
        if target in _INFLIGHT:
            return
        if target in _GIVEUP and budget.suppressed(_GIVEUP, target, _stamp(target)):
            return                        # 同 (path, stamp) 自家超限过：不再排队重建（防忙循环）
        _INFLIGHT[target] = Future()
        _QUEUE.append(target)
        if _WORKER is not None and _WORKER.is_alive():
            return
        _WORKER = threading.Thread(target=_drain, daemon=True, name="git-scope-index")
    _WORKER.start()


def _drain():
    """串行消费队列；结果写回 Future，等的人（events_of）才拿得到。"""
    while True:
        with _LOCK:
            if not _QUEUE:
                globals()["_WORKER"] = None
                return
            target = _QUEUE.pop(0)
            fut = _INFLIGHT.get(target)
        try:
            result = _refresh(target)
        except BaseException as e:
            if fut is not None and not fut.done():
                fut.set_exception(e)
        else:
            if fut is not None and not fut.done():
                fut.set_result(result)
        finally:
            with _LOCK:
                _INFLIGHT.pop(target, None)


def events_of(path):
    """转录路径 -> 归属事件列表（有界缓存 + 单飞 + 增量）；同步版，后台首建时用于等待。"""
    target = os.fspath(path)
    with _LOCK:
        hit = _INDEX.get(target)
        if hit and hit["key"] == _stamp(target) and time.monotonic() - hit["at"] < TTL:
            return list(hit["events"])
        pending = _INFLIGHT.get(target)
    if pending is not None:
        return list(pending.result(timeout=30) or [])
    if budget.suppressed(_GIVEUP, target, _stamp(target)):
        return []
    fut = Future()
    with _LOCK:
        if target in _INFLIGHT:
            return list(_INFLIGHT[target].result(timeout=30) or [])
        _INFLIGHT[target] = fut
    try:
        events = _refresh(target)
        fut.set_result(events)
    except BaseException:      # 读失败按无证据处理，绝不冒泡到 GET
        fail_log.note()
        return []
    finally:
        with _LOCK:
            _INFLIGHT.pop(target, None)
    return list(events)


def _stamp(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None, None


def _refresh(target):
    """增量：进度之后才读；文件变短（截断）就整份重建；冷定位只回看末尾 COLD_CAP。

    未配对的创建调用按原文有界保留（PENDING_CAP），和新行一起重算；这样
    "调用这轮落盘、结果下轮才落盘"也能配上，而不是被轮换挤掉。
    """
    key = _stamp(target)
    with _LOCK:
        prior = _INDEX.get(target)
    if key[0] is None:
        _store(target, key, [], 0, [])
        return []
    progress, merged, pending = 0, [], []
    if prior and key[1] >= prior["progress"] and key[1] >= (prior["key"][1] or 0):
        progress, merged = prior["progress"], list(prior["events"])
        pending = list(prior.get("pending") or [])
    elif prior is None and key[1] > COLD_CAP:
        progress = key[1] - COLD_CAP
    text = _read.tail(target, progress) if key[1] > progress else ""
    rows = [ln for ln in text.splitlines() if ln.strip()] if text else []
    if rows:
        found, waiting = add.split(pending + rows)
        merged.extend(found)
        pending = _pending(waiting)
    merged = merged[-MAX_EVENTS:]
    _store(target, key, merged, key[1], pending)
    return merged


def _pending(rows):
    """未配对调用：保最新直到字节上限，绝不整份缓存转录。"""
    kept, total = [], 0
    for raw in reversed(rows[-MAX_EVENTS * 4:]):
        total += len(raw.encode("utf-8")) + 1    # 与 budget 同口径：UTF-8 字节，不按字符
        if total > PENDING_CAP:
            break
        kept.append(raw)
    return list(reversed(kept))


def warming(path):
    """这条转录是不是"还在后台建索引"（用于区分索引中与最终无证据）。"""
    target = os.fspath(path)
    with _LOCK:
        if _INFLIGHT.get(target) is not None:
            return True
        hit = _INDEX.get(target)
        if not hit:
            return os.path.exists(target)
        return hit["key"] != _stamp(target)


def _store(target, key, events, progress, pending=()):
    """写入一条：超预算整条失效、单条超限保守拒写（见 budget 模块的预算语义）。"""
    entry = {"key": key, "events": events, "progress": progress, "at": time.monotonic(),
             "pending": list(pending)}
    with _LOCK:
        verdict = budget.place(_INDEX, target, entry, LIGHT_BUDGET, PENDING_BUDGET, MAX_ENTRIES)
        if verdict == budget.TOO_BIG:
            budget.mark(_GIVEUP, target, key)      # 只有"单条自身装不下"才值得记标记
        else:
            _GIVEUP.pop(target, None)              # 放进去了、或只是这次被挤掉：都不挡下次重建
