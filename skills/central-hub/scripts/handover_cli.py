#!/usr/bin/env python3
"""旧路径转接：交接插件已迁至 tower_plugins/handover/handover_cli.py。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import tower_plugins.handover.handover_cli as _impl
except ModuleNotFoundError as exc:
    if exc.name in ("tower_plugins", "tower_plugins.handover", "tower_plugins.handover.handover_cli"):
        _impl = None
    else:
        raise


def main(argv=None):
    return 0 if _impl is None else _impl.main(argv)


if __name__ == "__main__":  # 不看开关：调到这里的都是已在途的作业，半路拦下会留半截状态
    sys.exit(main())
