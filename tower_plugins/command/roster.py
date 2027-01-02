"""roster.py — 总指挥看得到的会话：状态、最近一句、正在问用户什么。只读。"""
import re

import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_app.features.web.chat.mirror_sessions as sessions
from tower_app.features.web.core import fail_log, mirror_plugins as plugins
from tower_app.features.web.core.mirror_mask import mask
from tower_plugins.hub_answer import questions

BUSY, BLOCKED = "在跑", "等确认"
ORDER = {"wait": 0, "run": 1, "done": 2, "idle": 3}
BRIEF = 180
_AWAIT = re.compile(r"^\W*AWAITING\W*[:：]", re.M)
_HEAD = re.compile(r"^\s*(?:#{1,6}\s+|[-*•]\s+|>\s*)", re.M)


def panes():
    """{身份: 会话}；会话服务读不到给 None。"""
    groups = sessions.sessions()
    return None if groups is None else {receipt.identity(p): p for _, ps in groups for p in ps}


def writable(pane):
    can = pane.get("can_send") if pane.get("source") == "desktop" else not pane.get("readonly")
    return bool(pane.get("sid") and can and not pane.get("identity_pending"))


def asking(pane, todo=False):
    """正在问用户的一组；没在问、读不出来都给 None。todo：连让用户自己去办的也算。"""
    try:
        return questions.read(pane, todo=todo)
    except Exception:  # noqa: BLE001 一条会话读不出来，不连累整页
        fail_log.note()
        return None


def asked(pane):
    """它正在问的是哪一轮；没在问给空串。"""
    return (asking(pane) or {}).get("turn", "") if pane else ""


def row(key, pane):
    ask, todo = asking(pane, todo=True), []
    if ask:
        todo = [a["text"] for a in ask["asks"] if a.get("todo")]
        ask["asks"] = [a for a in ask["asks"] if not a.get("todo")]
    wait = bool(ask) or pane["status"] == BLOCKED  # 只是空闲着、没事要用户拍或做的，不算等用户
    tone = "wait" if wait else {BUSY: "run", "做完": "done"}.get(pane["status"], "idle")
    hub = pane.get("hub") if pane.get("hub") in ("work", "personal") else ""
    return dict(key=key, id=pane["id"], name=mask(str(pane.get("name") or pane["id"])), agent=pane.get("agent") or "", hub=hub,
                tone=tone, busy=pane["status"] == BUSY, send=writable(pane), brief=mask(pane.get("sum") or ""),
                ago=pane.get("ago") or "", mt=pane.get("mt") or 0, ask=ask if ask and ask["asks"] else None, todo=todo)


def rows():
    """全部会话，等用户的在前、新的在前；读不到给 None。"""
    groups = sessions.sessions()
    if groups is None:
        return None
    sessions._enrich(groups)
    out = [row(receipt.identity(p), p) for _, ps in groups for p in ps]
    return sorted(out, key=lambda r: (ORDER[r["tone"]], -r["mt"]))


def scoped(found, scope):
    return [r for r in found if scope not in ("work", "personal") or r["hub"] == scope]


def plan(pane):
    """会话自己的任务清单，分五段。"""
    stages = {"已完成": [], "正在做": [], "等你": [], "等别人": [], "下一步": []}
    if not pane.get("sid"):
        return stages
    goals = plugins.ask("task.read", pane, sessions._line(pane["id"]), default=None, safe=True) or {}
    for goal in goals.get("goals", []):
        stage = "下一步"
        if goal.get("done_at"):
            stage = "已完成"
        elif goal.get("waiting"):
            stage = "等别人" if goal.get("wait_who") == "other" else "等你"
        elif goal.get("doing"):
            stage = "正在做"
        note = goal.get("wait_note")
        stages[stage].append(mask(goal["title"] + (" · " + note if note else "")))
    if not any(stages.values()):
        todo = plugins.ask("progress.load", pane["sid"], default=None, safe=True) or {}
        for item in todo.get("items", []):
            stage = {"completed": "已完成", "in_progress": "正在做"}.get(item["status"], "下一步")
            stages[stage].append(mask(item["content"]))
        if todo.get("next") and not stages["下一步"]:
            stages["下一步"].append(mask(todo["next"]))
    return stages


def brief(text):
    """一条回复的开头，去掉排版记号；末尾的「在等你」另有卡片显示，不算正文。"""
    body = _AWAIT.split(text or "", maxsplit=1)[0]
    flat = " ".join(_HEAD.sub("", body).replace("**", "").replace("`", "").split())
    return mask(flat[:BRIEF] + ("…" if len(flat) > BRIEF else ""))


def said(pane):
    """它这一轮说的话。收尾时单补了一段「在等你」的，把前一条正文接回来。"""
    last = questions.last_reply(pane)
    if not last or brief(last):
        return last
    path = sessions.transcript_path(pane)
    for role, _, text, *_ in reversed((path and sessions.messages(path)) or []):
        if role != "ai":
            break
        if brief(text):
            return text + "\n\n" + last
    return last
