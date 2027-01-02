#!/usr/bin/env python3
"""薄入口：转发到 tower_plugins.bots.memo_cli；插件不在时提示并退出 1。"""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # 直接跑时把仓库根放进查找路径
from tower_app.features.web.core import fail_log  # noqa: E402


def main(argv=None):
    try:
        import tower_plugins.bots.memo_cli as _real
    except ModuleNotFoundError as exc:
        if exc.name not in ("tower_plugins", "tower_plugins.bots", "tower_plugins.bots.memo_cli"):
            raise
        print("机器人插件没装，什么都没做", file=sys.stderr)
        return 1
    return _real.main(argv)


if __name__ == "__main__":
    fail_log.watch()
    raise SystemExit(main())
