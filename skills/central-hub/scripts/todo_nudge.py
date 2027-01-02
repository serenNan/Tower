#!/usr/bin/env python3
"""旧路径转接：todo_nudge 已搬到 tower_plugins/live_progress/todo_nudge.py。
插件文件夹不在或插件已关闭时安静退 0；其他错误照抛。兼容系统 Python 3.9。"""
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _load():
    try:
        from tower_plugins.live_progress import todo_nudge
        return todo_nudge
    except ModuleNotFoundError as error:
        if error.name in ("tower_plugins.live_progress", "tower_plugins.live_progress.todo_nudge"):
            return None
        raise


def main(argv=None, stdin=None):
    mod = _load()
    if mod is None:
        return 0
    return mod.main(argv, stdin)


if __name__ == "__main__":
    raise SystemExit(main())
