#!/usr/bin/env python3
"""旧入口转接（com.tower.ios-reinstall launchd 与机器页续签按钮）：指向 tower_plugins.ios_build.reinstall。
插件关闭或文件夹不存在时安静退出 0。"""
import importlib
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))


def main(argv=None):
    from tower_app.features.web.core import mirror_features as features
    if not features.enabled("ios_build"):
        return 0
    try:
        mod = importlib.import_module("tower_plugins.ios_build.reinstall")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("tower_plugins.ios_build"):
            return 0
        raise
    return mod.main(argv)


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch("iOS 自动续签")
    raise SystemExit(main())
