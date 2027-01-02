"""background.py — 后台定时活共用的循环：哪一轮出错都记一笔接着跑，不会悄悄停到下次重启。"""
import threading
import time

from tower_app.features.web.core import fail_log

RETRY = 60  # 连「该等多久」都算不出来时先等这么多秒
_REAL_SLEEP = time.sleep


def every(step, gap, first=0, name="", stop_event=None):
    """起一个后台线程：先等 first 秒，再一轮轮跑 step()。gap 是两轮之间的秒数，或每轮现算的函数。防重复启动由调用方管。
    传了 stop_event（threading.Event）时，set() 后在当前等待或本轮结束时退出循环。"""
    def _wait(seconds):
        if stop_event is not None and time.sleep is _REAL_SLEEP:
            return stop_event.wait(seconds)
        time.sleep(seconds)
        return bool(stop_event and stop_event.is_set())

    def loop():
        if first and _wait(first):
            return
        while stop_event is None or not stop_event.is_set():
            try:
                step()
            except Exception:  # noqa: BLE001  后台线程不能死
                fail_log.note()
            if stop_event is not None and stop_event.is_set():
                return
            try:
                wait = gap() if callable(gap) else gap
            except Exception:  # noqa: BLE001
                fail_log.note()
                wait = RETRY
            if _wait(wait):
                return
    threading.Thread(target=loop, daemon=True, name=name or None).start()
