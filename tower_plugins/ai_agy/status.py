"""状态行补全：终端底栏读不全时，用会话记录和额度缓存补空缺。"""
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.features.web.chat.mirror_status_fill import _used
from tower_plugins.ai_agy import records


def fill(st, path):
    """agy：模型与思考档位优先用终端实时值，读不出时才用会话记录最后一条 MODEL 步补空缺
    （档位已在模型名尾部拆开）；5h/周额度取 agy 额度缓存（按模型归组），与 Claude 一致显示「已用 X%」，
    缓存过期/没有就仍是未知，不编数。"""
    info = records.latest(path) if path else {}
    if not info.get("model") and not st.get("model"):
        return st
    out = dict(st)
    # 终端刚切过模型时底栏已经是新值，记录里还是旧值：只填空缺，绝不把实时值覆回旧值。
    if not out.get("model") and info.get("model"):
        out["model"] = records.model_name(info["model"])
    if not out.get("effort") and info.get("effort"):
        out["effort"] = info["effort"]
    model = out.get("model") or info.get("model")
    q = plugins.ask("quota.agy_for_model", model, default=None, safe=True) if model else None
    if q:
        for key, used in (("five", q.get("five_used")), ("seven", q.get("seven_used"))):
            if used is not None and not out.get(key):   # 该组没有这一档就不写这个键（前端据缺键不画那行）
                out[key] = _used(used)
    if out == st:
        return st
    return dict(out, source="record") if out.get("source") == "unknown" else out
