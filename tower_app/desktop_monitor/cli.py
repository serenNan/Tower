"""旧命令行转接：python3 -m tower_app.desktop_monitor.cli -> tower_plugins.desktop_monitor.cli。
插件关闭或文件夹不存在时安静退出 0。"""
import importlib
import sys

from tower_app.features.web.core import mirror_features as features


def main(argv=None):
    if not features.enabled("desktop_monitor"):
        return 0
    try:
        mod = importlib.import_module("tower_plugins.desktop_monitor.cli")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("tower_plugins.desktop_monitor"):
            return 0
        raise
    return mod.main(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
