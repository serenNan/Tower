"""后台到点检测；请求热路径仅复制内存快照，不 stat/读取待办或元数据。"""
import copy, hashlib, json, threading, time

import tower_plugins.remind.mirror_remind_store as store

_LOCK = threading.Lock()
_PUBLISH_LOCK = threading.Lock()
_DATA = {"items": [], "tok": "0"}
_RETRY = {}
_THREAD = None
_STOP = None


def snapshot():
    with _LOCK:
        return copy.deepcopy(_DATA)


def stamp():
    with _LOCK:
        return _DATA["tok"]


def publish(now=None):
    with _PUBLISH_LOCK:
        items = store.refresh(now)
        for item in items:
            item.pop("notified", None)
        token = hashlib.sha1(json.dumps(items, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        with _LOCK:
            _DATA.update(items=items, tok=token)
        return snapshot()


def _notify(item):
    from tower_app.features.web.core import mirror_plugins
    return mirror_plugins.tell("remind_due", item)  # False = 没弹出来，30 秒后再试；没人收也算发过


def tick(now=None, notify=None):
    """单次后台检测，供测试注入时钟/发送器；失败每 occurrence 最多30秒重试一次。"""
    now = time.time() if now is None else now
    rows = store.refresh(now)
    publish(now)
    live = {(x["id"], x["at"]) for x in rows}
    for key in list(_RETRY):
        if key not in live:
            _RETRY.pop(key, None)
    for item in rows:
        key = item["id"], item["at"]
        if not item["due"] or item["notified"] or now < _RETRY.get(key, 0):
            continue
        current = next((x for x in store.refresh(now) if (x["id"], x["at"]) == key), None)
        if current is None or not current["due"] or current["notified"]:
            continue
        _RETRY[key] = now + 30
        try:
            if (notify or _notify)(item) is not False:
                store.mark_notified(item["id"], item["at"], now)
        except Exception as exc:
            print(f"[mirror] 提醒通知失败: {type(exc).__name__}", flush=True)


def _loop(stop, notify):
    while not stop.is_set():
        try:
            tick(notify=notify)
        except Exception as exc:
            print(f"[mirror] 提醒检测失败: {type(exc).__name__}", flush=True)
        stop.wait(1)


def start(notify=None):
    global _THREAD, _STOP
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return _THREAD
        _STOP = threading.Event()
        _THREAD = threading.Thread(target=_loop, args=(_STOP, notify), daemon=True, name="mirror-reminders")
        _THREAD.start()
        return _THREAD


def stop():
    global _THREAD, _STOP
    with _LOCK:
        if _STOP is not None:
            _STOP.set()
        _STOP = None
        _THREAD = None
