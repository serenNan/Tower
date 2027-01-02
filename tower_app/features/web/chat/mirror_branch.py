"""mirror_branch.py — 过滤已证实回退分支，以及被当前主线替代的未回复用户提交。"""
import json
import re
import threading

from tower_app.features.web.core.mirror_transcript import _classify, _tail_lines, _texts, transcript_path

_POINTS = {}  # sessionId -> 本进程已提交的 Restore 回退点；回答过的分支仍需此证据
REVISION = 0  # 回退证据先于文件变化或晚于预热时，都要让解析缓存失效
_LOCK = threading.Lock()
CHAIN = {"user", "assistant", "attachment", "system"}


def _norm(text):
    return " ".join(re.sub(r"\[Image #\d+\]", "", text).split())


def _user(o):
    """只认真实用户文字；工具结果、系统包装和其他会话转达不能证明新分支。"""
    if o.get("type") != "user" or o.get("isMeta") or o.get("isCompactSummary") or o.get("isSidechain"):
        return ""
    text = "\n".join(_texts("user", (o.get("message") or {}).get("content")))
    c = _classify("user", text)
    return text if c and c[0] == "me" else ""


def checkpoint(objs, sid, text):
    """动作提交前唯一定位用户消息，并保存当时末条 uuid；任何歧义都不猜。"""
    if not sid or not _norm(text):
        return None
    nodes = [o for o in objs if o.get("uuid") and not o.get("isSidechain") and o.get("type") in CHAIN]
    ids = {o["uuid"] for o in nodes}
    if len(ids) != len(nodes) or {o.get("sessionId") for o in nodes} != {sid}:
        return None
    hits = [o for o in nodes if _user(o) and _norm(_user(o)) == _norm(text)]
    if len(hits) != 1 or "parentUuid" not in hits[0]:
        return None
    cut = hits[0]
    if cut["parentUuid"] and cut["parentUuid"] not in ids:
        return None
    return {"sid": sid, "cut": cut["uuid"], "parent": cut["parentUuid"], "end": nodes[-1]["uuid"]}


def capture(pane, text):
    """只读末尾，消息太大或父节点不在尾窗就不登记回退点。"""
    if not pane.get("sid"):
        return None
    path = transcript_path(pane)
    if not path:
        return None
    try:
        lines, _ = _tail_lines(path)
        objs = []
        for line in lines:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict):
                objs.append(o)
        return checkpoint(objs, pane["sid"], text)
    except OSError:
        return None


def confirm(point):
    """仅由已成功返回的 Restore conversation 动作登记；不是从历史记录推断。"""
    global REVISION
    if point:
        with _LOCK:
            points = _POINTS.setdefault(point["sid"], [])
            if not any(p["cut"] == point["cut"] for p in points):
                points.append(point)
                REVISION += 1


def _anchored(by, uid):
    """回退点之前的父链也必须可读且无环；压缩新根不会裁剪根之前的记录。"""
    seen = set()
    while uid:
        if uid in seen or uid not in by:
            return False
        seen.add(uid)
        uid = by[uid].get("parentUuid")
    return True


def _abandoned(nodes, point):
    """新用户确实从回退点父节点另起一支后，只删原回退点的明确后代。"""
    by = {o["uuid"]: o for o in nodes}
    cut, parent = point["cut"], point["parent"]
    if len(by) != len(nodes) or cut not in by or point["end"] not in by or (parent and parent not in by):
        return set()
    if by[cut].get("parentUuid") != parent:
        return set()
    if not _anchored(by, parent):
        return set()
    end = next(i for i, o in enumerate(nodes) if o["uuid"] == point["end"])
    fresh = [o for o in nodes[end + 1:] if _user(o)]
    if not fresh or fresh[0].get("parentUuid") != parent:
        return set()  # 沿旧分支继续、压缩后换根或父节点不明，都不能证明回退成功
    children = {}
    for o in nodes:
        children.setdefault(o.get("parentUuid"), []).append(o["uuid"])
    gone, pending = set(), [cut]
    while pending:
        uid = pending.pop()
        if uid in gone:
            return set()
        gone.add(uid)
        pending.extend(children.get(uid, ()))
    if any(o["uuid"] in gone for o in fresh):
        return set()
    return gone


def _unanswered(nodes):
    """仅裁掉当前父链已替代、且只带普通附件的未回复用户分支。"""
    by = {o["uuid"]: o for o in nodes}
    if len(by) != len(nodes):
        return set()
    live, uid = set(), nodes[-1]["uuid"]
    while uid in by:
        if uid in live:
            return set()
        live.add(uid)
        uid = by[uid].get("parentUuid")
    children, latest = {}, {}
    for i, o in enumerate(nodes):
        children.setdefault(o.get("parentUuid"), []).append(o)
        if o["uuid"] in live and _user(o):
            latest[o.get("parentUuid")] = i
    gone = set()
    for i, o in enumerate(nodes):
        parent = o.get("parentUuid")
        if not parent or o["uuid"] in live or not _user(o) or latest.get(parent, -1) <= i:
            continue
        if parent not in live:
            continue  # 尾窗可缺旧历史，但替代分支的公共父节点必须可读
        pending, cut = list(children.get(o["uuid"], ())), {o["uuid"]}
        while pending:
            child = pending.pop()
            attachment = child.get("attachment", {})
            if (child["uuid"] in cut or child.get("type") != "attachment"
                    or not isinstance(attachment, dict) or attachment.get("type") == "queued_command"):
                break  # 回答、工具结果或正常插话存在时，父链本身不能证明撤回
            cut.add(child["uuid"])
            pending.extend(children.get(child["uuid"], ()))
        else:
            gone.update(cut)
    return gone


def current(objs, side=False):
    """明确 Restore 证据优先；无证据时仅过滤可确定被替代的未回复提交。"""
    if side:
        return objs
    chain = [o for o in objs if not o.get("isSidechain") and o.get("type") in CHAIN]
    nodes = [o for o in chain if o.get("uuid")]
    sids = {o.get("sessionId") for o in nodes}
    if not nodes or len(sids) != 1:
        return objs
    points = _POINTS.get(next(iter(sids)), ())
    ids = {o["uuid"] for o in nodes}
    # 已知回退点的尾部水位缺失时，不能把读不到的回答当成没有回答。
    complete = (len(nodes) == len(chain) and all("parentUuid" in o for o in nodes)
                and all(p["end"] in ids for p in points))
    gone = _unanswered(nodes) if complete else set()
    for point in points:
        gone.update(_abandoned(nodes, point))
    return [o for o in objs if o.get("uuid") not in gone] if gone else objs
