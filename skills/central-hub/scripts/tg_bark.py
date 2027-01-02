#!/usr/bin/env python3
"""旧路径转接：实际实现在 tower_plugins/notify/tg_bark.py；插件文件夹不在或关掉时安静退 0。"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))

try:
    import tower_plugins.notify.tg_bark as _impl
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.notify", "tower_plugins.notify.tg_bark"):
        raise
    _impl = None

if _impl is not None:
    if __name__ != "__main__":
        sys.modules[__name__] = _impl
    from tower_plugins.notify.tg_bark import *  # noqa: F401,F403

    def _cli_main(argv):
        from tower_app.features.web.core import mirror_features
        return _impl._cli_main(argv) if mirror_features.enabled("notify") else None
else:
    def key_for(kind): return None
    def bark_notify(title, body, kind="tg", path=""): return None
    def notify(title, text, kind="tg", path=""): return None
    def notify_task(task, text): return None
    def _cli_main(argv): return None

if __name__ == "__main__":
    _cli_main(sys.argv[1:])
