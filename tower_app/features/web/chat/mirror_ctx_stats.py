"""mirror_ctx_stats.py — 上下文环小卡片的「已开 / 花费」：读 claude-hud 状态栏每次刷新落的 session-stats/<transcript 文件名>.json
（目录可用 TOWER_SESSION_STATS 覆盖），口径同 Claude Code /usage 的 Total duration (wall) / Total cost。只读一个几十字节的小文件；缺项不返回。"""
import json, math, os
from pathlib import Path


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else None


def fmt_dur(ms):
    """毫秒 -> 19h 50m / 45m / <1m；不合法返回空。"""
    if _num(ms) is None:
        return ""
    m = int(ms // 60000)
    return "<1m" if m < 1 else f"{m}m" if m < 60 else f"{m // 60}h {m % 60}m"


def fmt_cost(usd):
    return "" if _num(usd) is None else f"${usd:.2f}"


def read(path):
    """transcript 路径 -> {ran, cost}，只含读得到的项。"""
    d = Path(os.environ.get("TOWER_SESSION_STATS") or Path.home() / ".claude/plugins/claude-hud/session-stats")
    stem = Path(str(path)).stem
    if not stem:
        return {}
    try:
        j = json.loads((d / f"{stem}.json").read_text())
    except (OSError, ValueError):
        return {}
    j = j if isinstance(j, dict) else {}
    out = {"ran": fmt_dur(j.get("ms")), "cost": fmt_cost(j.get("cost"))}
    return {k: v for k, v in out.items() if v}
