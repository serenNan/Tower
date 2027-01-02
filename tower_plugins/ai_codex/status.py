"""Codex 状态行补数：终端底栏在窄窗口被截断时，从会话记录补模型、档位与周额度。"""
import math
import os

import tower_app.features.web.chat.mirror_ctx as mirror_ctx


def _used(pct):
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not math.isfinite(pct):
        return None
    return {"pct": max(0, min(100, round(pct))), "kind": "used"}


def fill(st, pane, path):
    path = os.fspath(path or "")
    if path.startswith("codex-canonical:"):
        path = mirror_ctx._find(dict(pane, sid=pane.get("sid") or path.partition(":")[2]))
    turn, _, limits, _ = mirror_ctx._codex_latest(path) if path else ({}, {}, {}, None)
    week = limits.get("primary") or {}
    used = week.get("used_percent") if week.get("window_minutes") == 10080 else None
    found = {"model": mirror_ctx.model_name(turn.get("model")) or None, "effort": turn.get("effort") or None,
             "seven": _used(used)}
    out = dict(st)
    for key, value in found.items():
        if not out.get(key) and value:
            out[key] = value
    if out == st:
        return st
    return dict(out, source="record") if out.get("source") == "unknown" else out
