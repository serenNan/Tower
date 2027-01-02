"""自动登记父子归属：组长页签里新开的执行者窗口，自动挂到该组长名下，不靠组长记得跑 set-pane-parent。

判据：窗口里有 agent、不在台账、还没登记过，且它所在页签里恰好只有一条台账任务线（组长）。
登记走现成命令（以组长身份跑 msg.py set-pane-parent），登记后「完成自动通知组长」的链路随之生效。
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

import tower_app.features.web.home.mirror_docs_index as dix
from tower_plugins.messages import pane_parent as mirror_pane_parent
import tower_app.features.web.chat.mirror_parent as mirror_parent
import tower_app.features.web.chat.mirror_sessions as sess

INTERVAL, MAX_TRIES, RETRY_COOLDOWN = 15, 3, 300
MSG_PY = Path(__file__).resolve().parents[2] / "bin/msg.py"
_DONE, _TRIES, _RETRY_AFTER, _THREAD = set(), {}, {}, None
_STOP = threading.Event()


def candidates(rows, tasks, records):
    """-> [(子 pane, 组长会话 id)]。rows 是当前所有会话行；records 是已登记的 {子 pane: 记录}。"""
    leaders = {}
    for p in rows:
        if p["id"] in tasks:
            leaders.setdefault(p.get("tab_id"), []).append(p)
    out = []
    for p in rows:
        mine = leaders.get(p.get("tab_id")) or []
        if p["id"] in tasks or p["id"] in records or not p.get("agent") or len(mine) != 1:
            continue
        leader = mine[0]
        if leader.get("sid") and not leader.get("identity_pending"):
            out.append((p["id"], leader["sid"]))
    return out


def register(child, leader_sid):
    """以组长身份登记；返回错误文字，成功为空串。"""
    try:
        r = subprocess.run([sys.executable, str(MSG_PY), "--session", leader_sid, "set-pane-parent", child],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        return type(exc).__name__
    return "" if r.returncode == 0 else (r.stderr.strip() or r.stdout.strip() or f"退出码 {r.returncode}")[-200:]


def tick():
    groups = sess.sessions()
    if not groups:
        return
    rows = [p for _, ps in groups for p in ps]
    live_ids = {p["id"] for p in rows if p.get("id")}
    _DONE.intersection_update(live_ids)
    for stale in [k for k in _TRIES if k not in live_ids]:
        _TRIES.pop(stale, None)
    for stale in [k for k in _RETRY_AFTER if k not in live_ids]:
        _RETRY_AFTER.pop(stale, None)
    records = mirror_pane_parent.load(mirror_parent.database_path())
    if records is None:  # 库读不到时不猜，等下一轮
        return
    now = time.monotonic()
    for child, leader_sid in candidates(rows, dix.by_pane(), records):
        if child in _DONE or _RETRY_AFTER.get(child, 0) > now:
            continue
        error = register(child, leader_sid)
        if not error:
            _DONE.add(child)
            _TRIES.pop(child, None)
            _RETRY_AFTER.pop(child, None)
            print(f"[mirror] 自动登记归属 {child}：已挂到组长名下", flush=True)
            continue
        _TRIES[child] = _TRIES.get(child, 0) + 1
        if _TRIES[child] >= MAX_TRIES:  # 连续失败先冷却，避免刷屏，冷却后自动重试
            _TRIES[child] = 0
            _RETRY_AFTER[child] = now + RETRY_COOLDOWN
            print(f"[mirror] 自动登记归属 {child}：暂缓重试（{RETRY_COOLDOWN}s），{error}", flush=True)
    mirror_pane_parent.clear_cache()


def _loop():
    while not _STOP.is_set():
        try:
            tick()
        except Exception as exc:
            print(f"[mirror] 自动登记归属失败: {type(exc).__name__}", flush=True)
        if _STOP.wait(INTERVAL):
            break


def start():
    global _THREAD
    _STOP.clear()
    if _THREAD is None or not _THREAD.is_alive():
        _THREAD = threading.Thread(target=_loop, daemon=True, name="mirror-auto-parent")
        _THREAD.start()
    return _THREAD


def stop():
    _STOP.set()
