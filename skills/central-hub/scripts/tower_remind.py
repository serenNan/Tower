#!/usr/bin/env python3
"""旧路径转接：实际实现在 tower_plugins/remind/tower_remind.py；插件没装或没打开时说明并退 1，免得以为提醒已设好。"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))

from tower_app.features.web.core import fail_log, mirror_features

try:
    import tower_plugins.remind.tower_remind as _impl
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.remind", "tower_plugins.remind.tower_remind"):
        raise
    _impl = None


def _off():
    print("提醒插件没装/没打开，什么都没设", file=sys.stderr)
    return 1


if _impl is not None:
    if __name__ != "__main__":
        sys.modules[__name__] = _impl
    from tower_plugins.remind.tower_remind import *  # noqa: F401,F403

    def _entry(argv):
        if not mirror_features.enabled("remind"):
            return _off()
        return _impl.main(argv)
else:
    def main(argv=None, now=None):
        return _off()

    _entry = main

if __name__ == "__main__":
    fail_log.watch()
    sys.exit(_entry(sys.argv[1:]))
