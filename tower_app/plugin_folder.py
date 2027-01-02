"""自带插件目录 tower_plugins/ 整个不在时的替身：顶着它的名字，只认用户自己装的那些（写法与 tower_plugins/__init__.py 一致）。"""
import os
import sys
from pathlib import Path


def folders():
    main = str(Path(__file__).resolve().parents[1]).split("/.claude/worktrees/")[0]
    return [Path(os.environ.get("TOWER_PLUGINS_DIR") or f"{main}/.local/plugins")]


__path__ = [str(folder) for folder in folders()]
sys.modules["tower_plugins"] = sys.modules[__name__]
