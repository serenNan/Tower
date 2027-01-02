#!/usr/bin/env python3
"""旧路径转接：停放插件已迁至 tower_plugins/parking/park_start.py。"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))
try:
    import tower_plugins.parking.park_start as _impl
except ModuleNotFoundError as exc:
    if exc.name in ("tower_plugins", "tower_plugins.parking", "tower_plugins.parking.park_start"):
        _impl = None
    else:
        raise


def main(argv=None):
    return 0 if _impl is None else _impl.main(argv)


if __name__ == "__main__":
    if _impl is None:
        sys.exit("停放插件没装，什么都没做")
    from tower_app.features.web.core import fail_log, mirror_features
    if not mirror_features.enabled("parking"):
        sys.exit("停放插件没打开，什么都没做")
    fail_log.watch()
    sys.exit(main())
