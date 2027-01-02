#!/usr/bin/env python3
"""旧路径转接：转发到 tower_plugins.hub.closeout.close_line；插件不在时提示并退出 1。"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    import tower_plugins.hub.closeout.close_line as _real
except ModuleNotFoundError as exc:
    if exc.name not in ('tower_plugins', 'tower_plugins.hub', 'tower_plugins.hub.closeout', 'tower_plugins.hub.closeout.close_line'):
        raise
    _real = None

if _real is not None:
    if __name__ == "__main__":
        from tower_app.features.web.core import fail_log
        fail_log.watch()
        raise SystemExit(_real.main())
    sys.modules[__name__] = _real
else:
    def main(argv=None):
        print("总管派活插件没装/没打开，什么都没做", file=sys.stderr)
        return 1

    if __name__ == "__main__":
        raise SystemExit(main())
