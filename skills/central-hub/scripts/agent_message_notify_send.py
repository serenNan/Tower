#!/usr/bin/env python3
"""旧路径转接：转发到 tower_plugins.messages.notify_send；插件不在时安静退出 0。"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    import tower_plugins.messages.notify_send as _real
except ModuleNotFoundError as exc:
    if exc.name not in ('tower_plugins', 'tower_plugins.messages', 'tower_plugins.messages.notify_send'):
        raise
    _real = None

if _real is not None:
    if __name__ == "__main__":
        raise SystemExit(_real.main())
    sys.modules[__name__] = _real
else:
    def main(argv=None, stdin=None):
        return 0

    if __name__ == "__main__":
        raise SystemExit(main())
