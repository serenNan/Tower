#!/usr/bin/env python3
"""旧路径转接：转发到 tower_plugins.hub.board.hub_ctx_guard；插件不在时安静退出 0。"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    import tower_plugins.hub.board.hub_ctx_guard as _real
except ModuleNotFoundError as exc:
    if exc.name not in ('tower_plugins', 'tower_plugins.hub', 'tower_plugins.hub.board', 'tower_plugins.hub.board.hub_ctx_guard'):
        raise
    _real = None

if _real is not None:
    if __name__ == "__main__":
        raise SystemExit(_real.main(sys.argv[1:]))
    sys.modules[__name__] = _real
else:
    def main(argv=None):
        return 0

    if __name__ == "__main__":
        raise SystemExit(main())
