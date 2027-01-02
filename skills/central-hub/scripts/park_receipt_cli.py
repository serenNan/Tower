#!/usr/bin/env python3
"""旧路径转接：停放插件已迁至 tower_plugins/parking/park_receipt_cli.py。"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))
try:
    import tower_plugins.parking.park_receipt_cli as _impl
except ModuleNotFoundError as exc:
    if exc.name in ("tower_plugins", "tower_plugins.parking", "tower_plugins.parking.park_receipt_cli"):
        _impl = None
    else:
        raise


def main(argv=None):
    return 0 if _impl is None else _impl.main(argv)


if __name__ == "__main__":  # 不看开关：调到这里的都是已在途的作业，半路拦下会留半截状态
    sys.exit(main())
