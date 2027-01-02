"""session_state.py — 核心会话运行态归一化（等你点选 / 推进中 / 后台运行 / 待你指示 / 空闲）。"""


def state_of(member):
    """根据核心会话字典判出当前所处阶段，供看板与进度预测插件共用。"""
    if member.get("status") == "等确认":
        return "等你点选"
    if member.get("status") == "在跑":
        return "推进中"
    if member.get("own_bg") or member.get("builtin_subs"):
        return "后台运行"
    if member.get("line") == "you" and member.get("line_root", member["id"]) == member["id"]:
        return "待你指示"
    return "空闲"
