"""起会话时的模型和档位：这个工具能选哪些、选好后变成什么启动参数。机器人换工具、分享换工具共用。"""
from tower_app.features.sessions import ai
from tower_app.features.web.chat import mirror_model_catalog as catalog, mirror_model_switch as switch


def efforts(tool, model_id):
    """这个模型真能用的档位；没单独记的用工具通用的。"""
    for key, _, levels, _default in catalog.levels(tool):
        if key == model_id and levels:
            return [one for one in switch.efforts(tool) if one in levels]
    allowed = catalog.efforts(tool).get(model_id)
    return [one for one in switch.efforts(tool) if not allowed or one in allowed]


def models(tool):
    if not ai.can(tool, "model_args") or ai.can(tool, "launch"):
        return []  # 启动方式写死的工具：不给选，页面写明
    return [{"id": m["id"], "label": m["label"], "efforts": efforts(tool, m["id"])} for m in switch.models(tool)]


def args(tool, model, effort):
    """选好的模型和档位 -> 启动参数；没得选的工具返回 None，用它自己的固定起法。选得不对抛 ValueError，文字给用户看。"""
    found = {m["id"]: m for m in models(tool)}
    if not found:
        if model or effort:
            raise ValueError("这个工具不能指定模型和档位")
        return None
    if model not in found:
        raise ValueError("请选择模型")
    if effort not in found[model]["efforts"]:
        raise ValueError("请选择这个模型支持的思考档位")
    if any(key == model and effort in levels for key, _, levels, _default in catalog.levels(tool)):
        got = ai.call(tool, "model_args", f"{model}-{effort}", "")  # 档位并在模型编号里
    else:
        got = ai.call(tool, "model_args", switch.by_id(tool)[model]["arg"], effort)
    return ai.call(tool, "with_profile", got) if ai.can(tool, "with_profile") else got
