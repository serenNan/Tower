"""旧位置转接：python3 -m tower_app.features.web.share.visitor_cli 仍按此路径调用。"""
import sys

try:
    from tower_plugins.share import visitor_cli as _real
except ImportError:
    def main(argv=None):
        print("未安装分享插件，无法使用访客连接命令", file=sys.stderr)
        return 1
else:
    main = _real.main
    if __name__ != "__main__":
        sys.modules[__name__] = _real

if __name__ == "__main__":
    raise SystemExit(main())
