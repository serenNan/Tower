"""herdr 命令行调用：全进程串行，别让并发轮询把 herdr 的 socket 顶空。只用标准库。"""
import os, subprocess, threading, time

HERDR = os.path.expanduser("~/.local/bin/herdr")

# herdr 的 socket 顶不住并发轮询——多个调用同时 pane read 会让它整片返回空。
# 所有调用串行化，并留一点间隔。
_HERDR_LOCK = threading.Lock()
_last_call = [0.0]


def _hd(*args, timeout=10):
    with _HERDR_LOCK:
        gap = time.time() - _last_call[0]
        if gap < 0.06:
            time.sleep(0.06 - gap)
        try:
            r = subprocess.run([HERDR, *args], capture_output=True, text=True, timeout=timeout)
        finally:
            _last_call[0] = time.time()
        return r
