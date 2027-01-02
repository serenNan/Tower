#!/usr/bin/env python3
"""旧路径转接：实际实现在 tower_plugins/telegram/tg_topic_push.py；插件文件夹不在或关掉时安静退 0。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))

from tower_app.features.web.core import fail_log, mirror_features

try:
    import tower_plugins.telegram.tg_topic_push as _impl
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.telegram", "tower_plugins.telegram.tg_topic_push"):
        raise
    _impl = None

if _impl is not None:
    if __name__ != "__main__":
        sys.modules[__name__] = _impl
    from tower_plugins.telegram.tg_topic_push import *  # noqa: F401,F403

    def _entry():
        if not mirror_features.enabled("telegram"):
            return 0
        return _impl._dispatch(sys.argv[1:])
else:
    def _entry():
        return 0

if __name__ == "__main__":
    fail_log.watch()
    raise SystemExit(_entry())
