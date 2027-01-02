"""旧路径转接：转发到 tower_plugins.messages.bridge；插件不在时提示并退出 1。"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    import tower_plugins.messages.bridge as _real
except ModuleNotFoundError as exc:
    if exc.name not in ('tower_plugins', 'tower_plugins.messages', 'tower_plugins.messages.bridge'):
        raise
    _real = None

if _real is not None:
    if __name__ == "__main__":
        from tower_app.features.web.core import fail_log
        fail_log.watch()
        raise SystemExit(_real.main())
    sys.modules[__name__] = _real
else:
    def main(argv=None, *, stdin=None, stdout=None):
        print("会话互发消息插件没装/没打开，什么都没做", file=sys.stderr)
        return 1

    if __name__ == "__main__":
        raise SystemExit(main())
