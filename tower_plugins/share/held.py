"""held.py — 换工具期间客户发的话：先收下，换完、没换成或取消之后按先后送进客户现在的会话，客户关了页面也送。"""
import sys
import threading
import time

from . import store, switch

WATCH_EVERY, WATCH_MAX = 3.0, 3600.0
HELD = "已收到，正在换新助手，换好会自动送过去"
OFF_WAIT = 600  # 取消后旧会话可能还在写交接：这段时间里它没停下就先不送客户的话
_mu, _locks, _watching = threading.Lock(), {}, set()


def _off_lately(share):
    run = share.get("swap") or ""
    return run.startswith(switch.OFF) and time.time() - float(run[1:].split(":")[0]) < OFF_WAIT


def _writing(share, pane):
    """刚取消、旧会话那一轮还没停：这时插话进去，后面剩下的交接内容会被当成给客户的回答。"""
    return _off_lately(share) and (pane or {}).get("status") == "在跑"


def _held(share):
    return [q for q in store.list_queue(share_id=share["id"]) if q["auto"]]


def hold(share, text, deliver=None, find_pane=None):
    """换的过程中客户发的话先收下，不进旧会话（那边的交接已经写了，新会话看不到）；前面收下的还没送完时，后来的也排在后面。
    -> (状态码, 说明)；没在换、或本来就要审批返回 None。"""
    if share["exec_policy"] != "direct":
        return None
    moving = switch.busy(share)
    if not moving and not _held(share) and not (find_pane and _off_lately(share) and _writing(share, find_pane(share["pane_id"]))):
        return None
    if not store.enqueue_message(share["id"], text, auto=1):
        return 429, "正在换新助手，等一会儿再发"
    if deliver and find_pane:
        _watch(share["id"], deliver, find_pane)
    return 202, HELD if moving else "已收到，稍后自动送过去"


def _watch(share_id, deliver, find_pane):
    """客户发完就关了页面也要送到：后台等换完再送。同一条分享只留一个。"""
    with _mu:
        if share_id in _watching:
            return
        _watching.add(share_id)
    threading.Thread(target=_wait_and_send, args=(share_id, deliver, find_pane), daemon=True, name="share-switch-send").start()


def _wait_and_send(share_id, deliver, find_pane):
    end = time.monotonic() + WATCH_MAX
    try:
        while time.monotonic() < end:
            time.sleep(WATCH_EVERY)
            share = store.get_by_id(share_id)
            with _mu:  # 判完没有积压就在同一把锁里注销：这之后新来的话会另起等待
                if not store.is_active(share) or not _held(share):
                    _watching.discard(share_id)
                    return
            try:
                settle(share, find_pane(share["pane_id"]), deliver)
            except Exception as exc:  # 这一轮没送成，下一轮再来；原因留一行
                print(f"[share-switch] {share_id} 送达没成：{type(exc).__name__}", file=sys.stderr)
    except BaseException:
        with _mu:
            _watching.discard(share_id)
        raise
    with _mu:
        _watching.discard(share_id)


def settle(share, pane, deliver):
    """换完、没换成或取消之后，把收下的话按先后送进客户现在的会话；换成了就收工。访客页来取对话时和后台都会做，同时只有一个在送。"""
    held = _held(share)
    if not share.get("swap") and not held or switch.busy(share) or _writing(share, pane):
        return
    with _mu:
        lock = _locks.setdefault(share["id"], threading.Lock())
    if not lock.acquire(blocking=False):
        return
    try:
        if held and not _send_held(share["id"], pane, deliver):
            return
        if share.get("swap") and share["pane_id"] != (switch.state(share) or {}).get("old_pane", share["pane_id"]):
            _clear(share)
    finally:
        lock.release()


def _send_held(share_id, pane, deliver):
    """-> 收下的话是否都处理完了。每一句送之前重读设置：主人中途暂停就先等着，改成只读或审批就交给主人定。"""
    from tower_app.features.sessions import session_wake
    from . import api
    for item in _held({"id": share_id}):
        now = store.get_by_id(share_id)
        if not store.is_active(now) or now["paused"] or switch.busy(now):
            return False
        if now["mode"] != "interactive" or now["exec_policy"] != "direct" or session_wake.would_stray(now["pane_id"]):  # 休眠的会话不替访客叫醒
            _by_owner(item["id"])
            continue
        code, _ = api.approve({"queue_id": item["id"], "action": "approve"}, deliver=deliver, find_pane=lambda _pid: pane)
        if code != 200:
            left = store.get_queue(item["id"]) or {}
            if left.get("status") == "pending" and not left.get("send_id"):  # 结果不明，不能自动再送
                _by_owner(item["id"])
            return False  # 没送到的下一轮再试
    return True


def _by_owner(queue_id):
    with store._tx() as con:
        con.execute("UPDATE share_queue SET auto=0 WHERE id=?", (queue_id,))


def _clear(share):
    """收工；这期间主人又开始换一次的话，不能把新的那次抹掉。"""
    with store._tx() as con:
        con.execute("UPDATE shares SET swap='' WHERE id=? AND swap=?", (share["id"], share["swap"]))
