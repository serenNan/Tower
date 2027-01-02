"""mirror_todo.py — 会话的任务清单：Claude 的 TodoWrite（取最新一次）、新版 TaskCreate/TaskUpdate（从头回放）、
Codex 的 update_plan。尾窗读不到开头时 TaskUpdate 可能对不上号，退回只显示当前项（partial）。文字过 mask。"""
from tower_app.features.web.core.mirror_mask import display

ST = ("pending", "in_progress", "completed")
CUT = 200


def _item(content, status, active="", owner=""):
    return {"content": display(str(content or ""))[:CUT], "status": status if status in ST else "pending",
            "activeForm": display(str(active or ""))[:CUT], "owner": display(str(owner or ""))[:64] or None}


def _d(x):
    return x if isinstance(x, dict) else {}


def replay(events, whole=True):
    """events 旧->新 [(工具名, input, toolUseResult)] -> {"items","done","total","cur","partial"}；没有任务返回 None。
    whole=False 表示尾窗没读到文件开头。"""
    items, ids, partial, cur = [], {}, False, ""
    for name, inp, tur in events:
        inp = _d(inp)
        if name in ("TodoWrite", "update_plan"):
            raw = inp.get("todos") or inp.get("plan") or []
            items = [_item(t.get("content") or t.get("step"), t.get("status"), t.get("activeForm")) for t in raw if isinstance(t, dict)]
            ids, partial, cur = {}, False, ""
        elif name == "TaskCreate":
            tid = str(_d(_d(tur).get("task")).get("id") or len(ids) + 1)
            if not whole and not ids and tid != "1":
                partial = True
            ids[tid] = _item(inp.get("subject"), "pending", inp.get("activeForm"))
            items.append(ids[tid])
        elif name == "TaskUpdate":
            tid, st = str(inp.get("taskId")), inp.get("status")
            it = ids.get(tid)
            if it is None:
                partial = True
                if st == "in_progress":
                    cur = display(str(inp.get("activeForm") or inp.get("subject") or f"任务 #{tid}"))[:CUT]
            elif st == "deleted":
                items.remove(it)
                del ids[tid]
            else:
                if st in ST:
                    it["status"] = st
                if inp.get("subject"):
                    it["content"] = display(str(inp["subject"]))[:CUT]
                if inp.get("activeForm"):
                    it["activeForm"] = display(str(inp["activeForm"]))[:CUT]
    run = next((i for i in items if i["status"] == "in_progress"), None)
    cur = (run["activeForm"] or run["content"]) if run else cur
    if not items and not cur:
        return None
    return {"items": items, "done": sum(i["status"] == "completed" for i in items), "total": len(items), "cur": cur, "partial": partial}
