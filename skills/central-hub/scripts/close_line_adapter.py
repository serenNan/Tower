#!/usr/bin/env python3
"""旧路径转接：转发到 tower_plugins.hub.closeout.close_line_adapter；纯库模块，插件不在时为空。"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    import tower_plugins.hub.closeout.close_line_adapter as _real
except ModuleNotFoundError as exc:
    if exc.name not in ('tower_plugins', 'tower_plugins.hub', 'tower_plugins.hub.closeout', 'tower_plugins.hub.closeout.close_line_adapter'):
        raise
    _real = None

if _real is not None and __name__ != "__main__":
    sys.modules[__name__] = _real
