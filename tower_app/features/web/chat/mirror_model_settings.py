"""mirror_model_settings.py — 网页切模型/档位的全局串行锁；各工具自己的全局设置读写与还原在对应接入插件内。"""
import contextlib
import threading

_LOCK = threading.Lock()


@contextlib.contextmanager
def hold(timeout=30):
    """全局串行：拿到锁 yield True，等超时 yield False（调用方回「另一个切换在进行」）。"""
    got = _LOCK.acquire(timeout=timeout)
    try:
        yield got
    finally:
        if got:
            _LOCK.release()
