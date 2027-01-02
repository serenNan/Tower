"""旧路径转接：宿主安装脚本已迁至 tower_app/features/sessions/setup/。"""
import importlib

from tower_app.features.sessions.setup.setup_cli import main

_MOVED = frozenset(("setup_base", "setup_cli", "setup_ext", "setup_files",
                    "setup_hooks", "setup_hooks_agy", "setup_hosts", "setup_mcp", "setup_toml"))

__all__ = ["main", *_MOVED]


def __getattr__(name):
    if name in _MOVED:
        return importlib.import_module(f"tower_app.features.sessions.setup.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
