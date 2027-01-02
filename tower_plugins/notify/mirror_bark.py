"""会话回复按开关推手机和桌面。台账线一律走 mirror_bark_line；
下面按开关的旧链只剩常驻台/总管这类非台账会话：每 pane 30 秒最多一条，冷却内攒最新。
推不推由 mirror_bark_event 决定（structured 状态 / 本轮正文信号），普通回答、纯问答、还没收尾的一轮
都不推；两条链共用一个事件指纹与去重表，同一件事只推一次。"""
import threading, time

from tower_app.features.web.core import fail_log
import tower_plugins.notify.mirror_bark_deliver as deliver
import tower_plugins.notify.mirror_bark_event as ev
import tower_plugins.notify.mirror_bark_line as line
import tower_app.features.web.chat.awaiting_done as awaiting_done
import tower_plugins.notify.mirror_bark_live as live
import tower_plugins.notify.mirror_bark_store as store
import tower_plugins.notify.mirror_desktop_notify as desktop
import tower_plugins.notify.mirror_notify_inbox as inbox

COOLDOWN = 30
INTERVAL = 10
_STATE = {}   # pane -> {"seen": 已处理的末条 key, "pending": 待推文字, "sent": 上次推送时间}
_THREAD = None
_STOP = None
_EVENT = threading.Event


def tick(now=None, notify=None, panes=None, groups=None):
    now = time.time() if now is None else now
    if panes is None and groups is None:
        import tower_app.features.web.chat.mirror_sessions as sess
        groups = sess.sessions() or []
    if notify is None:
        from tower_plugins.notify import tg_bark
        notify = lambda title, text: tg_bark.notify(title, text, 'chat')  # noqa: E731
    if groups is not None:
        panes = {p["id"]: p for _, ps in groups for p in ps}
        for step, run in (("撤过期通知", lambda: live.prune(panes)), ("清已划掉的旧标记", lambda: awaiting_done.sweep(panes.values(), lambda p: ev.turn_text(p)[0])),
                          ("整条线 Bark", lambda: line.tick(groups, notify, now))):
            try:
                run()
            except Exception as exc:  # 一步出错不连累后面的
                print(f"[mirror] {step}失败: {type(exc).__name__}", flush=True)
    if not panes:
        return   # 这一拍没取到会话，不能当成全关掉
    phone = set(store.enabled())
    computer = {pid for pid, pane in panes.items() if pane.get('hub') != 'aside'} - set(store.muted())  # 收在插件页面里的后台会话列表里看不见，不打扰
    on = phone | computer
    for k in [k for k in _STATE if k not in on]:   # 关掉的 pane 丢状态，重开时重新以当前末条为基线
        _STATE.pop(k, None)
        ev.forget(k)
    for pid in on:
        pane = panes.get(pid)
        if pane is None or pane.get("line_task"):
            continue   # 台账线（含其执行者）归整条线链
        try:
            r = ev.turn(pane)
        except OSError:
            continue
        st = _STATE.get(pid)
        if st is None:
            _STATE[pid] = {"seen": r[0] if r else None, "pending": r[1] if r and _unsent(pane) else None, "sent": 0}
            continue
        if pane.get("status") == ev.APPROVAL:   # 权限框 / 选择题卡在轮中：不等收尾，冷却到了就推
            if now - st["sent"] >= COOLDOWN and not live.ghost(pane, now):
                st["sent"] = now
                _push(pid, pane, notify, now, phone, computer)
            continue
        if r and r[0] != st["seen"]:
            st.update(seen=r[0], pending=r[1])
        if not st["pending"]:
            continue
        if r is None or r[0] != st["seen"]:   # 已经进了新一轮：上一轮的待拍作废，不补推旧事
            st["pending"] = None
            continue
        if now - st["sent"] < COOLDOWN:
            continue
        done = _push(pid, pane, notify, now, phone, computer)
        st.update(pending=None if done else st["pending"], sent=now)   # 没发出去：冷却后再试，进了新一轮就作废


def _unsent(pane):
    """看板重启前这一轮推过但手机没发出去、还在等重试。"""
    try:
        event = ev.pick(pane)
    except Exception:   # 判定出错就当没有：正式推送那一步会记日志
        fail_log.note()
        return False
    return event is not None and deliver.unsent(event) is not None


def _push(pid, pane, notify, now, phone, computer):
    """够格且没推过才推；判定出错只记一行日志，不打断线程。-> False 表示手机没发出去、还要再试。"""
    try:
        event = ev.pick(pane)
    except Exception as error:
        print(f"[mirror] Bark 判定失败: {type(error).__name__}", flush=True)
        return True
    if event is None or event.kind == "完成" and live.unfinished(live.background(pane), now, ev.turn_text(pane)[0]) is not None:
        return True   # 后台测试还没跑完、部署还没回来：跑完它自己会接着报

    def to_desktop():
        inbox.add(pid, pane['name'], event.kind, event.body)
        desktop.notify(pid, pane["name"], event.body)
    return deliver.push(event, now, desktop=to_desktop if pid in computer else None,
                        phone=(lambda: notify(pane["name"], event.body)) if pid in phone else None)


def _loop(stop_event):
    while not stop_event.is_set():
        try:
            tick()
        except Exception as exc:
            print(f"[mirror] Bark 通知检测失败: {type(exc).__name__}", flush=True)
        stop_event.wait(INTERVAL)


def start():
    global _THREAD, _STOP
    if _THREAD is None or not _THREAD.is_alive():
        _STOP = getattr(threading, "Event", _EVENT)()
        _THREAD = threading.Thread(target=_loop, args=(_STOP,), daemon=True, name="mirror-bark")
        _THREAD.start()
    return _THREAD


def stop():
    global _THREAD, _STOP
    if _STOP is not None:
        _STOP.set()
    _STOP = None
    _THREAD = None
