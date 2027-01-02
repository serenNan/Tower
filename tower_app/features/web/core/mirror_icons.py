"""通用图标：按名字取 Lucide 的线条路径（24×24，只描边）。名字在 https://lucide.dev/icons 查，核心和插件都用这一套，不另画。
表由 tools/lucide_icons.py 生成。"""
import functools
import json
from pathlib import Path

FILE = Path(__file__).with_name("icons") / "lucide.json"


@functools.cache
def _table():
    return json.loads(FILE.read_text(encoding="utf-8"))


def has(name):
    return isinstance(name, str) and name in _table()


def path(name):
    """名字 -> <path d> 的内容；没有这个名字抛 KeyError。"""
    return _table()[name]


def svg(name, cls=""):
    return f'<svg{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} viewBox="0 0 24 24" aria-hidden="true"><path d="{path(name)}"/></svg>'
