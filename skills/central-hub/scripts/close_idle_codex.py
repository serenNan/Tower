#!/usr/bin/env python3
"""旧路径转接：实际实现在 ai_codex 插件；插件关闭或目录不在时安静退出 0。"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))


def main(argv=None):
    from tower_app.features.sessions import ai
    return ai.call("codex", "close_idle", argv, default=0)


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
