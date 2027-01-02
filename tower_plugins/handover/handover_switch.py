"""交接时顺便换一种 AI 工具：旧会话照常写交接，新会话用选好的工具、模型和档位起。
别的插件（如分享）通过 handover.switch* 口子用；拿到的只有作业号、阶段和中文原因，没有回执凭据。"""
from tower_app.features.sessions import ai, session_live
from tower_app.features.sessions.launch import mirror_new_session as new_session, tool_args
import tower_plugins.handover.handover_evidence as evidence
import tower_plugins.handover.handover_initiate as initiate
import tower_plugins.handover.handover_store as store
import tower_plugins.handover.handover_state as state

# 还没轮到迁移完：对方仍在旧会话里
BUSY = (store.CREATED, store.AWAITING_DOC, store.LAUNCHING, store.AWAITING_ACK, store.MIGRATING)


def tools(current):
    """能换过去的工具：装着的、交接能核回执的；现在用的那个标 current。"""
    out = []
    for one in new_session.tools():
        key = one["key"]
        if key == current or key in evidence.SUPPORTED and new_session.ai_state.installed(key):
            out.append({"key": key, "name": one["name"], "current": key == current,
                        "models": [{**m, "effort": _effort(key, m)} for m in tool_args.models(key)] if key != current else []})
    return out


def blocked(pane):
    """这个会话压根不能一键换工具的原因；能换（或只是眼下在忙）返回空串。"""
    is_hub = evidence.is_hub(state._hub_name(pane, state._task_of(pane["id"]) or {}))
    return "总管手上有台账，不能一键换，让它走交接" if is_hub else ""


def _effort(tool, model):
    """没让人选档位：用这个模型自己的默认档，没有就取中档。"""
    own = next((d for key, _, _, d in tool_args.catalog.levels(tool) if key == model["id"]), "")
    return own if own in model["efforts"] else "medium" if "medium" in model["efforts"] else (model["efforts"] or [""])[0]


def begin(pane_id, tool, model=""):
    """-> (状态码, {id, state} 或 {reason})。"""
    pane = state._pane(pane_id) or {}
    found = next((t for t in tools(str(pane.get("agent") or "")) if t["key"] == tool), None)
    if not found:
        return 400, {"reason": "这个工具现在不能换过去"}
    if found["current"]:
        return 409, {"reason": "已经是这个工具了"}
    pick = next((m for m in found["models"] if m["id"] == model), found["models"][0] if found["models"] and not model else None)
    if found["models"] and not pick:
        return 400, {"reason": "请选择模型"}
    try:
        args = tool_args.args(tool, pick["id"], pick["effort"]) if pick else None
    except ValueError as exc:
        return 400, {"reason": str(exc)}
    to = {"new_runtime": tool, "new_args": list(args or []), "model": pick["id"] if pick else "", "effort": pick["effort"] if pick else "",
          "role": "", "provider": "", "profile": ""}
    return initiate.start(pane_id, session_live.HUB_CHOICES[0], to=to)


def _just_handed(job):
    """旧会话刚交完正文，后台执行者还没报到：头一分钟不算停住。"""
    age = store._age_seconds((job.get("doc") or {}).get("at"))
    return not job.get("worker") and age is not None and 0 <= age < 60


def status(handover_id):
    """-> {id, stage, busy, tool, reason, old_pane, new_pane, can_cancel, can_retry}；没有这个作业返回 None。"""
    try:
        job = store.read_job(handover_id)
    except (OSError, ValueError) as exc:
        return {"id": handover_id, "stage": "broken", "busy": False, "tool": "", "reason": str(exc), "old_pane": "", "new_pane": "",
                "can_cancel": False, "can_retry": False}
    if not job:
        return None
    stage = str(job.get("state") or "")
    stuck = store.recoverable(job) and not _just_handed(job)
    return {"id": handover_id, "stage": stage, "busy": stage in BUSY and not stuck, "tool": str(job.get("new_runtime") or job.get("runtime") or ""),
            "reason": str(job.get("reason") or "") or ("中途停住了" if stuck else ""), "old_pane": str(job.get("old_pane") or ""), "new_pane": str(job.get("new_pane") or ""), "model": str(job.get("model") or ""),
            "can_cancel": not store.abandon_refusal(job), "can_retry": not job.get("unlocked") and stage != store.AWAITING_DOC and (stuck or stage in (store.FAILED, store.CLOSE_FAILED))}


def retry(handover_id):
    return initiate.resume(handover_id)


def cancel(handover_id):
    """不换了：一步都没迁过才行。旧会话照常用；已经开出来的新窗口留着，由人决定关不关。"""
    try:
        store.abandon(handover_id)
    except store.BusyError as exc:
        return 409, {"reason": str(exc)}
    except ValueError as exc:
        return 409, {"reason": str(exc)}
    return 200, {"id": handover_id}
