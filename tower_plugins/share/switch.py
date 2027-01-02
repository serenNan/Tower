"""switch.py — 分享中换 AI 工具：主人点开始，旧会话写交接、新会话接手，备好后链接自动跟过去；没成就留在原来的会话。
交接本身由交接插件做（handover.switch* 口子），这里只管三件事：让主人选和看进度、把分享改绑到新会话、换的过程中收下客户的话。"""
import json
import time

from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.plugin_api import Refused

from . import store

FIND_WAIT = 20.0
OFF = "-"  # 「-时间:作业号」，主人取消过：没在换，但旧会话里留着写交接的内容，还得藏
STARTING, START_MAX = "starting:", 90  # 提示词正在发进旧会话、作业号还没拿到的那几秒


def _err(code, msg):
    return code, {"ok": False, "error": msg}


def past(share):
    """换过几次、每次之前是哪个会话：[{agent, sid, cwd, pane, note, at}]，旧的在前。"""
    try:
        got = json.loads(share.get("past") or "[]")
    except ValueError:
        return []
    return [x for x in got if isinstance(x, dict) and x.get("sid")] if isinstance(got, list) else []


def state(share):
    """这条分享换工具的进度；没在换返回 None。"""
    run = share.get("swap") or ""
    if run.startswith(STARTING):
        fresh = 0 <= time.time() - float(run.split(":")[1]) < START_MAX
        return {"stage": "created", "busy": True, "tool": "", "reason": "", "old_pane": share["pane_id"], "new_pane": "", "can_cancel": False, "can_retry": False} if fresh else None
    return plugins.ask("handover.switch_status", run, default=None, safe=True) if run and not run.startswith(OFF) else None


def busy(share):
    """正在换、客户还在旧会话里。"""
    got = state(share)
    return bool(got and got["busy"] and got["old_pane"] == share["pane_id"])


def _names():
    return {t["key"]: t["name"] for t in plugins.ask("handover.switch_tools", "", default=[], safe=True) or []}


def owner_view(share):
    """给主人看的进度；页面不需要窗口号。"""
    got = state(share)
    return {k: got[k] for k in ("stage", "busy", "tool", "reason", "can_cancel", "can_retry")} if got else None


def options(share_id, *, find_pane):
    share = store.get_by_id(share_id)
    if not store.is_active(share):
        return _err(404, "分享不存在或已失效")
    if not plugins.has("handover.switch"):
        return _err(409, "交接插件没开，不能换工具")
    if share["access"] == "session":
        return _err(409, "单开沙箱的分享不能换工具，请新建分享")
    pane = find_pane(share["pane_id"]) or {}
    return 200, {"ok": True, "tools": plugins.ask("handover.switch_tools", pane.get("agent") or "", default=[])}


def _not_ready(shares, tool):
    """沙箱档的分享：新工具的守卫得先装好，免得换到最后一步才发现接不了。"""
    from . import api
    if all(s["access"] == "full" for s in shares):
        return None
    if tool not in api.SANDBOX_AGENTS:
        return "这个工具还不支持沙箱，先把访问范围改成全权限再换"
    return api.sandbox_not_ready(agent=tool)


def _mates(share):
    """绑在同一个会话上的分享会一起换过去。"""
    return [s for s in store.list_for_pane(share["pane_id"]) if s["session_identity"] == share["session_identity"]]


def _set(ids, **fields):
    with store._tx() as con:
        for one in ids:
            con.execute(f"UPDATE shares SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), one))


def act(body, *, find_pane):
    """POST /api/shares/switch {id, action: start|retry|cancel, tool?, model?, tell?}"""
    if not isinstance(body, dict) or set(body) - {"id", "action", "tool", "model", "tell"} or not isinstance(body.get("id"), str) \
            or not all(isinstance(body.get(k, ""), str) for k in ("action", "tool", "model")) or not isinstance(body.get("tell", True), bool):
        return _err(400, "请求字段无效")
    share = store.get_by_id(body["id"])
    if not store.is_active(share):
        return _err(404, "分享不存在或已失效")
    if body.get("action") == "start":
        return _start(share, body, find_pane)
    if body.get("action") not in ("retry", "cancel") or not share["swap"] or share["swap"].startswith((OFF, STARTING)):
        return _err(400, "没有正在换的工具")
    now = state(share) or {}
    if body["action"] == "retry" and now.get("can_cancel"):  # 没换成之后客户可能又聊过：旧交接里没有这段，重新写一份再换
        code, got = act({"id": share["id"], "action": "cancel"}, find_pane=find_pane)
        if code != 200:
            return code, got
        code, again = _start(store.get_by_id(share["id"]), {"tool": now["tool"], "model": now.get("model") or "", "tell": bool(share["swap_note"])}, find_pane)
        return code, {**again, **{k: v for k, v in got.items() if k == "note"}}
    code, got = plugins.ask("handover.switch_" + body["action"], share["swap"], default=(409, {"reason": "交接插件没开"}))
    if code >= 400:
        return _err(code, got.get("reason") or "没办成，请稍后再试")
    if body["action"] == "cancel":
        _set([s["id"] for s in _mates(share)], swap=f"{OFF}{time.time():.3f}:{share['swap']}")
        if now.get("new_pane"):
            return 200, {"ok": True, "note": "上次开出来的新窗口还留着，用不上请到会话列表里关掉"}
    return 200, {"ok": True}


def _start(share, body, find_pane):
    code, got = options(share["id"], find_pane=find_pane)
    if code != 200:
        return code, got
    pane = find_pane(share["pane_id"])
    if not pane or store.pane_identity(pane) != share["session_identity"]:
        return _err(409, "找不到这条分享对应的会话，请稍后再试")
    if busy(share):
        return _err(409, "已经在换了")
    mates = _mates(share)
    if why := _not_ready([s for s in mates if store.is_active(s)], body.get("tool") or ""):
        return _err(409, why)
    was, claim = {s["id"]: s["swap"] for s in mates}, f"{STARTING}{time.time():.3f}"
    if not _claim(was, claim):
        return _err(409, "已经在换了")
    code = 500
    try:  # 先占住再发提示词：这几秒里客户的话也要收下
        code, got = plugins.ask("handover.switch", share["pane_id"], body.get("tool") or "", body.get("model") or "", default=(409, {"reason": "交接插件没开"}))
    finally:
        if code != 202:
            for one, old in was.items():
                _set([one], swap=old)
    if code != 202:
        return _err(code, got.get("reason") or "换不了，请稍后再试")
    _set([s["id"] for s in mates], swap=got["id"], swap_note=int(body.get("tell", True)))
    return 202, {"ok": True}


def _claim(was, claim):
    """几条分享一起占住；谁的状态变了（别的页面刚点过开始）就一条都不占。"""
    with store._tx() as con:
        rows = {r["id"]: r["swap"] for r in con.execute(f"SELECT id, swap FROM shares WHERE id IN ({','.join('?' * len(was))})", tuple(was))}
        if rows != was:
            return False
        con.executemany("UPDATE shares SET swap=? WHERE id=?", [(claim, one) for one in was])
    return True


def _seen(pane_id, runtime):
    """新会话出现在会话列表里、带上了会话编号才算数：访客页按同一份列表认会话。"""
    import tower_app.features.web.chat.mirror_sessions as sess
    end = time.monotonic() + FIND_WAIT
    while True:
        pane = next((p for _, ps in sess.sessions(force=True) or [] for p in ps if p["id"] == pane_id), None)
        if pane and pane.get("sid") and pane.get("agent") == runtime:
            return pane
        if time.monotonic() >= end:
            raise Refused("新会话还没出现在会话列表里，分享先留在原会话")
        time.sleep(1)


def move_session(job):
    """交接的一步：旧会话上没撤销的分享全部改绑到新会话（令牌、期限、权限都不动）。没有分享就不碰。"""
    old_pane, new_pane = str(job["old_pane"]), str(job["new_pane"])
    rows = [s for s in store.list_for_pane(old_pane) if s["pane_id"] == old_pane and s["session_identity"].endswith(":" + str(job.get("old_session") or "?"))]
    if not rows:
        return {"ok": True, "moved": 0}
    pane = _seen(new_pane, str(job.get("new_runtime") or job.get("runtime") or ""))
    from .guard import install
    for s in rows:
        if s["access"] != "full" and store.is_active(s) and (why := install.share_block(pane["sid"], pane["agent"])):
            raise Refused(f"分享「{s['title']}」是沙箱档：{why}")
    with store._tx() as con:
        for s in rows:
            agent, _, sid = s["session_identity"].partition(":")
            chain = past(s) + [{"agent": agent, "sid": sid, "cwd": str(job.get("cwd") or ""), "pane": old_pane, "at": time.time(),
                                "note": bool(s["swap_note"]) and s["swap"] == str(job.get("id"))}]
            con.execute("UPDATE shares SET pane_id=?, session_identity=?, past=?, swap=CASE WHEN swap LIKE '-%' THEN '' ELSE swap END WHERE id=?",
                        (new_pane, store.pane_identity(pane), json.dumps(chain[-10:], ensure_ascii=False), s["id"]))
    return {"ok": True, "moved": len(rows)}


def moved_to(pane_id):
    """这个窗口的分享换到哪去了：主人还开着旧会话的弹窗时给个去处。"""
    with store._tx() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM shares WHERE revoked=0 AND past!='' ORDER BY created_at DESC LIMIT 200")]
    hit = next((r for r in rows if (past(r) or [{}])[-1].get("pane") == pane_id and r["pane_id"] != pane_id), None)
    if not hit:
        return None
    tool = hit["session_identity"].split(":")[0]
    return {"pane": hit["pane_id"], "tool": _names().get(tool, tool)}
