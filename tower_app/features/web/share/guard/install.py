"""旧位置转接：python3 -m tower_app.features.web.share.guard.install 仍按此路径调用。"""
import sys

try:
    from tower_plugins.share.guard import install as _real
except ImportError:
    def main(argv=None):
        print("未安装分享插件，无法执行守卫安装命令", file=sys.stderr)
        return 1
else:
    main = _real.main
    if __name__ != "__main__":
        sys.modules[__name__] = _real

if __name__ == "__main__":
    sys.exit(main())
