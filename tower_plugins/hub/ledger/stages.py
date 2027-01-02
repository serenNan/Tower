"""stages.py — 任务线阶段：两种线型的阶段表，tasks.py set --stage/--flow 时校验并记历史。"""

FLOWS = {
    "改码": ["接单", "排查", "方案", "等批", "实现", "审核", "合并", "部署", "关闭"],
    "只读": ["接单", "调研", "出结果", "等批", "等回复", "关闭"],
}


def flow_of(task):
    """线型：显式设过的为准，否则按当前阶段猜（只读线专有阶段 -> 只读），都没有算改码。"""
    if task.get("flow") in FLOWS:
        return task["flow"]
    return "只读" if task.get("stage") in set(FLOWS["只读"]) - set(FLOWS["改码"]) else "改码"


def apply(task, now, stage=None, flow=None):
    """改线型 / 阶段；阶段变了才往 stages 追加 {stage, at}。阶段不在该线型里抛 ValueError。"""
    if flow is not None:
        if flow not in FLOWS:
            raise ValueError(f"线型只能是 {'/'.join(FLOWS)}")
        task["flow"] = flow
    if stage is None or stage == task.get("stage"):
        return
    if stage not in FLOWS["改码"] + FLOWS["只读"]:
        raise ValueError(f"阶段 {stage} 不认识，可选：{FLOWS}")
    if flow is None and "flow" not in task:
        task["flow"] = "只读" if stage in set(FLOWS["只读"]) - set(FLOWS["改码"]) else "改码"
    if stage not in FLOWS[flow_of(task)]:
        raise ValueError(f"{flow_of(task)}线没有「{stage}」阶段：{'→'.join(FLOWS[flow_of(task)])}")
    task["stage"] = stage
    task.setdefault("stages", []).append({"stage": stage, "at": now})
