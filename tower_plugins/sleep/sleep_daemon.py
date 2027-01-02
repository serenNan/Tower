"""后台闲置巡检守护线程：标记/清除「建议休眠」；用户打开了自动休眠，才让到点的会话真的睡下。"""
import threading
import time

from tower_plugins.sleep import sleep_auto as auto
from tower_plugins.sleep import sleep_guard as guard
from tower_plugins.sleep import sleep_store as store
from tower_app.features.web.core import fail_log

SCAN_INTERVAL = 60.0
VIEWED_TTL = 90.0  # 前端最近 90 秒内轮询过的会话视为「正在查看」
_LOCK = threading.Lock()
_VIEWED = {}  # pane_id -> monotonic ts
_STOP = None  # 当前运行中巡检线程的停止信号；插件关闭时置位退出


def touch_viewed(pane_id):
    pid = str(pane_id or "").strip()
    if not pid:
        return
    with _LOCK:
        _VIEWED[pid] = time.monotonic()


def viewed_panes():
    cutoff = time.monotonic() - VIEWED_TTL
    with _LOCK:
        stale = [k for k, v in _VIEWED.items() if v < cutoff]
        for k in stale:
            _VIEWED.pop(k, None)
        return set(_VIEWED)


def scan_once(sessions_fn, *, now=None):
    """执行一轮闲置检查，只更新「建议休眠」标记（这里绝不自动休眠），返回当前建议休眠的 pane_id 列表。"""
    cfg = store.get_config()
    suggest = cfg.get("enabled", True)
    if not suggest:
        store.clear_all_suggestions()
        if not cfg["auto_enabled"]:
            return []  # 自动休眠也靠下面记的闲置时刻，两样都关了才不用看
    groups = sessions_fn() or []
    all_panes = [p for _, ps in groups for p in ps]
    live_ids = {p.get("id") for p in all_panes if p.get("id")}
    for old_pid in list(store.get_suggestions()):
        if old_pid not in live_ids:
            store.clear_suggestion(old_pid)
    act = store.get_activity_map()
    cur = time.time() if now is None else float(now)
    suggested = []
    for p in all_panes:
        pid = p.get("id")
        if not pid:
            continue
        status = p.get("status") or ""
        if status not in guard.IDLE_DISPLAY and status != store.SLEEP_STATUS:
            store.touch_activity(pid, cur)
            continue
        if pid not in act:
            store.touch_activity(pid, cur)
            continue
        if not suggest:
            continue
        ok, _ = guard.can_suggest(
            p, now=cur, last_active=act.get(pid),
            all_panes=all_panes, cfg=cfg,
        )
        if ok:
            latest_act = store.get_activity_map().get(pid)
            if latest_act is not None and float(latest_act) > float(act.get(pid, 0)):
                continue
            idle_mins = max(int(cfg.get("idle_minutes", store.DEFAULT_IDLE_MINUTES)),
                            int((cur - float(act.get(pid, cur))) // 60))
            store.set_suggestion(pid, idle_mins, name=p.get("name") or pid, ts=cur)
            suggested.append(pid)
        else:
            store.clear_suggestion(pid)
    return suggested


def auto_once(sessions_fn):
    if not store.get_config()["auto_enabled"]:
        return []
    return auto.sweep([p for _, ps in sessions_fn() or [] for p in ps], viewed_panes())


def start(sessions_fn):
    global _STOP
    with _LOCK:
        if _STOP is not None and not _STOP.is_set():
            return
        ev = threading.Event()
        _STOP = ev

    def _loop():
        while not ev.wait(SCAN_INTERVAL):
            for step in (scan_once, auto_once, lambda _: auto.guard_terminals()):  # 一样出错不耽误另外两样
                try:
                    step(sessions_fn)
                except Exception:
                    fail_log.note()

    threading.Thread(target=_loop, name="tower-idle-sleep", daemon=True).start()


def stop():
    global _STOP
    with _LOCK:
        if _STOP is not None:
            _STOP.set()
            _STOP = None
