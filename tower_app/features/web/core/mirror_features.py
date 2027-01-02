"""mirror_features.py — 业务模块开关。`<主仓库>/.local/features.json`（`TOWER_FEATURES_FILE` 可覆盖）形如 {"issues": false}：
只有字面量 false 才关；文件缺失、损坏、顶层非对象、缺项、其它取值一律开；PARTS 里的模块目录不在（没装）也算关。所有开关口子只走 enabled() / disabled()。
读取便宜：按 (路径, mtime_ns, size) 缓存解析结果，且至多每 TTL 秒 stat 一次，其余调用只比较一次时间。"""
import importlib
import json
import os
import time
from pathlib import Path

TTL = 1.0
_now = time.monotonic   # 绑定在 import 时：别的测试 patch time.monotonic 的 side_effect 不会被这里消耗
_NEVER = (-1e9, None, frozenset())   # (上次检查时刻, 文件签名, 被关的模块名)
_cache = _NEVER
_FEATURES = Path(__file__).resolve().parents[2]
PARTS = {}  # 可整目录卸载的独立模块 -> 必须存在的目录；目录不在自动视为关闭
MISSING = frozenset(n for n, need in PARTS.items() if not all(any((_FEATURES / d).glob("*.py")) for d in need))  # 只剩缓存的空壳目录算没装


def part(name, module):
    """没装返回 None；装了就 import tower_app.features.<module>，代码坏了照常抛错。"""
    return None if name in MISSING else importlib.import_module(f"tower_app.features.{module}")


def path():
    env = os.environ.get("TOWER_FEATURES_FILE")
    if env:
        return Path(env)
    return Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0]) / ".local" / "features.json"


def _parse(file):
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return frozenset()
    return frozenset(k for k, v in data.items() if v is False) if isinstance(data, dict) else frozenset()


def disabled():
    """被关闭或没装的模块名集合（默认空）；热路径，TTL 内只做一次时间比较。"""
    global _cache
    now = _now()
    checked, sig, off = _cache
    if now - checked < TTL:
        return off
    file = path()
    try:
        stat = file.stat()
        new = (str(file), stat.st_mtime_ns, stat.st_size)
    except OSError:
        new = (str(file), None, None)
    if new != sig:
        off = MISSING | (_parse(file) if new[1] is not None else frozenset())
    _cache = (now, new, off)
    return off


def enabled(name):
    return name not in disabled()


def reset():
    """清缓存，下次调用重新 stat；测试或改文件后要立刻生效时用。"""
    global _cache
    _cache = _NEVER
