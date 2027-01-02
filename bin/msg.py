#!/usr/bin/env python3
"""薄入口：转发到 tower_plugins.messages.cli；插件不在时提示并退出 1。"""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # 直接跑时把仓库根放进查找路径
from tower_app.features.web.core import fail_log  # noqa: E402


def main(argv=None, service=None):
    try:
        import tower_plugins.messages.cli as _real
    except ModuleNotFoundError as exc:
        if exc.name not in ("tower_plugins", "tower_plugins.messages", "tower_plugins.messages.cli"):
            raise
        _real = None
    if _real is None:
        print("会话互发消息插件没装/没打开，什么都没做", file=sys.stderr)
        return 1
    return _real.main(argv, service)


if __name__ == "__main__":
    fail_log.watch()
    raise SystemExit(main())
