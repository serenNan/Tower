"""status_refresh.py — 定时补刷各会话的 board-status（在等什么、说到哪、花费）。
一轮结束时由各自的 hook 写；这里兜底：一轮还没完、被 Esc 打断、hook 没跑成时，状态也跟得上会话记录。
只读会话记录的新增部分，不读屏、不出页面。"""
import sys
import threading
import time

import tower_app.features.sessions.herdr_cli as pb

INTERVAL = 20
_thread = None


def open_panes():
    """现在开着的窗口 [(窗口号, 会话号, 两个当前目录)]；herdr 读不到给 None。"""
    panes = pb._list("pane", "list").get("panes")
    return None if panes is None else [(p["pane_id"], (p.get("agent_session") or {}).get("value"), p.get("cwd"), p.get("foreground_cwd"))
                                       for p in panes]


def tick():
    for pane in pb._list("pane", "list").get("panes", []):
        pb._status(pane)


def _loop():
    while True:
        try:
            tick()
        except Exception as e:  # 线程不能死：记一行，下一轮再来
            print(f"[status_refresh] {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        time.sleep(INTERVAL)


def start():
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_loop, daemon=True, name="status-refresh")
        _thread.start()
