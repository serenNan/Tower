"""钩子快速入口：不扫描全部插件、不加载图标库，按约定路径调入该工具的钩子函数。"""
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "tower_plugins"


def run(key, module, func, *args, default=None):
    pid = f"ai_{key}"
    if not (ROOT / pid / "plugin.json").is_file():
        return default
    fn = getattr(importlib.import_module(".".join(("tower_plugins", pid, module))), func, None)
    return fn(*args) if callable(fn) else default
