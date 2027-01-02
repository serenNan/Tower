"""Claude Code 状态行补数：终端底栏读不出模型/思考档位/额度时，用会话记录与 claude-hud 缓存补上。"""
import math

import tower_app.features.web.chat.mirror_ctx as mirror_ctx
from tower_app.features.web.core import mirror_plugins
import tower_app.features.web.chat.mirror_effort_note as mirror_effort_note


def _used(pct):
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not math.isfinite(pct):
        return None
    return {"pct": max(0, min(100, round(pct))), "kind": "used"}


def fill(st, pane, path):
    out = dict(st)
    _, model, effort, _ = mirror_ctx.latest(path) if path else (None, "", "", None)
    if effort:
        out["effort"] = effort
    if path and (changed := mirror_effort_note.pending(path)):  # 刚用 /effort 切过、下一轮回复还没出来
        out["effort"] = changed
    if not out.get("model") and path:  # 底栏读不出时用记录；刚用 /model 切过、还没出下一条回复的以切换结果为准
        out["model"] = mirror_ctx.model_name(mirror_effort_note.pending_model(path) or model) or None
    if out.get("five") is None or out.get("seven") is None:
        q = mirror_plugins.ask("quota.claude", default=None, safe=True)
        if q and not q["stale"]:  # 缓存超过半小时不拿来填，宁可未知
            out["five"] = out.get("five") or _used(q["five"])
            out["seven"] = out.get("seven") or _used(q["seven"])
    if out.get("source") == "unknown" and any(out.get(k) for k in ("model", "effort", "five", "seven")):
        out["source"] = "record"
    return out
