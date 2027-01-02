"""line_status.py — 整条线状态：组长 + 全部执行者按 herdr 真实运行状态判定，AWAITING 文本不参与。

old=有人弹权限框/选择题（立刻）；run=有人在跑、后台子代理未回、后台指令未结束（line_bg 读 transcript）、或全停不满 5 秒；
只剩后台指令时仍归 run 档，但 line_bg="shell"、颜色蓝（--oth）、文字「后台运行中」，持有指令的成员另打 own_bg；
Monitor 也算后台任务（同样蓝），但单独在 info 里给 monitors 数量，不参与「后台指令跑了多久」的提醒计时。
info 里的 bg_last 是最近一个后台指令/子代理的启动时间：活是不是还没干完，由通知按它和最后回复时间判。
you=台账线全停满 5 秒（待你指示）；idle=常驻台/总管全停。执行者 = 登记的子 pane（owner 链），兜底同 tab 唯一台账线。
防抖计时放在进程内存里，由看板请求和 Bark 线程共同推进，不另起定时器。"""
import threading
import time

import tower_app.features.web.home.line_bg as line_bg
from tower_app.features.web.core import session_meta

BLOCKED, RUNNING = "等确认", "在跑"
SHELL_REMINDER = 600  # 只用于后台指令提醒
AGENT_CAP = 1800  # 后台子代理跑满 30 分钟还没回通知（多半丢了通知），也算待你指示；比 shell 宽，正常审查/调研会跑得久
HANDOFF = 5  # 组长派完活到执行者开跑之间有一两秒空档：停不满这几秒仍算在跑，盖住交接时闪橙/多推一条
LABEL = {"old": "等你点选", "run": "在跑", "you": "待你指示", "idle": "空闲"}
BG_LABEL, BG_COLOR = "后台运行中", "var(--oth)"  # 只剩后台指令：沿用现有配色 token --oth（蓝，各配色深浅都有），不另造色值
TAG = {"q1": "urgent", "q4": "later"}  # 台账 quadrant（总管分配）-> 紧急标签；其余都算普通
TAG_ORDER = {"urgent": 0, "normal": 1, "later": 2}
_lock = threading.Lock()
_stop, _shell, _agent, _info = {}, {}, {}, {}
_boot = [True]  # 进程刚起第一轮：已经停着的线不再等交接那几秒（不然 8792 一重启全部先绿 5 秒）


def reset():
    with _lock:
        for d in (_stop, _shell, _agent, _info):
            d.clear()
        _boot[0] = False


def info(root):
    return _info.get(root, {})


def _is_line(p, tasks):
    return p["id"] in tasks  # 「#Q DS 执行」这类带编号的执行者不在台账，归到同 tab 的台账线


def _roots(panes, tasks):
    by = {p["id"]: p for p in panes}

    def top(p):  # 沿 owner 往上爬，碰到台账线就停：线挂在常驻台/另一条线下面时仍是独立一条线
        seen = {p["id"]}
        while p["id"] not in tasks and p.get("owner") in by and p["owner"] not in seen:
            p = by[p["owner"]]
            seen.add(p["id"])
        return p["id"]

    root = {p["id"]: top(p) for p in panes}
    tabs = {}
    for p in panes:
        if _is_line(p, tasks):
            tabs.setdefault((p.get("workspace_id"), p.get("tab_id")), []).append(p["id"])
    for p in panes:  # 没登记父的执行者：同 tab 只有一条台账线才并进去
        if root[p["id"]] == p["id"] and not _is_line(p, tasks):
            ls = tabs.get((p.get("workspace_id"), p.get("tab_id")), [])
            if len(ls) == 1:
                root[p["id"]] = ls[0]
    return root


def _line(r, ms, is_line, now, bg, cold=False):
    blocked = next((p for p in ms if p.get("status") == BLOCKED), None)
    if blocked:
        _stop.pop(r, None)
        return "old", {"target": blocked["id"]}
    if any(p.get("status") == RUNNING for p in ms):
        _stop.pop(r, None), _shell.pop(r, None), _agent.pop(r, None)
        return "run", {}
    if not is_line:
        return "idle", {}
    shells = agents = monitors = 0
    since = asince = last = None
    owners = []
    for p in ms:
        n = (bg or line_bg.pending)(p)
        if n.get("shells"):
            owners.append(p["id"])
        shells, agents = shells + (n.get("shells") or 0), agents + (n.get("agents") or 0)
        monitors += n.get("monitors") or 0
        if n.get("shell_since") and (since is None or n["shell_since"] < since):
            since = n["shell_since"]
        if n.get("agent_since") and (asince is None or n["agent_since"] < asince):
            asince = n["agent_since"]
        last = max(filter(None, (last, n.get("last"))), default=None)
    real = max(0, shells - monitors)  # Monitor 算后台任务（线蓝），但不算「指令在跑」
    extra = {}
    if monitors:
        extra["monitors"] = monitors
    if last:
        extra["bg_last"] = last
    if agents:
        first = _agent.setdefault(r, now)  # 同 shell：有启动时间按墙钟，没有按首次看到
        ran = time.time() - asince if asince else now - first
        if ran < AGENT_CAP:
            _stop.pop(r, None)
            return "run", {**extra, "bg": "agent"}
        extra["agent_min"] = int(ran // 60)
    else:
        _agent.pop(r, None)
    if shells:
        first = _shell.setdefault(r, now)  # 有启动时间按墙钟算（重启不归零），没有按首次看到算
        _stop.pop(r, None)
        extra.update(bg="shell", bg_ids=owners, cmds=real)
        if real:  # 提醒只给真实后台指令，Monitor 到点自己收不催
            ran = time.time() - since if since else now - first
            extra.setdefault("bg_last", since or first)
            if ran >= SHELL_REMINDER:
                extra.update(shell_min=int(ran // 60), shell_key=since or first)
        return "run", extra
    else:
        _shell.pop(r, None)
    first, wall = _stop.setdefault(r, (now - HANDOFF if cold else now, time.time()))
    if now - first < HANDOFF:
        return "run", extra
    return "you", {**extra, "since": first, "since_wall": wall}


def annotate(groups, tasks, now=None, bg=None):
    """给每个 pane 写 line（old/run/you/idle）、color（CSS 变量）、line_label、line_root；返回 {pane_id: line}。"""
    now = time.monotonic() if now is None else now
    panes = [p for _, ps in groups or [] for p in ps]
    by = {p["id"]: p for p in panes}
    root = _roots(panes, tasks)
    members = {}
    for p in panes:
        members.setdefault(root[p["id"]], []).append(p)
    out = {}
    with _lock:
        for r, ms in members.items():
            is_line = _is_line(by[r], tasks)
            task = tasks.get(r) or {}
            tag = TAG.get(task.get("quadrant")) or session_meta.tag_of(r, by[r].get("sid")) or "normal"
            st, extra = _line(r, ms, is_line, now, bg, _boot[0])
            _info[r] = extra
            blue = extra.get("bg") == "shell"
            for p in ms:
                p.update(line=st, line_root=r, line_task=is_line, line_tag=tag, line_ident=[str(task.get("id", "")), str(task.get("created") or "")], line_label=LABEL[st], color=f"var(--{st})")
                p.pop("line_bg", None), p.pop("own_bg", None)
                if blue:
                    p.update(line_bg="shell", line_label=BG_LABEL, color=BG_COLOR, **({"own_bg": True} if p["id"] in extra["bg_ids"] else {}))
                out[p["id"]] = st
        _boot[0] = False
        for d in (_stop, _shell, _agent, _info):  # 线没了就清计时
            for k in [k for k in d if k not in members]:
                d.pop(k, None)
    return out


def layer(r):
    """列表分层与按钮分级共用：被弹框卡住的不论标签都归「急」层（0），其余按标签。"""
    return 0 if r["line"] == "old" else TAG_ORDER[r["tag"]]


def waitlist(groups, now=None):
    """待你指示列表：弹框（old）在前，其余按紧急标签（急/普通/稍后）再按刚停的在前；常驻/总管不列。"""
    now = time.monotonic() if now is None else now
    rows = []
    for _, ps in groups or []:
        for p in ps:
            if p.get("hub") == "aside":  # 收在插件页面里的后台会话，不占「待你指示」
                continue
            if p.get("line_root") != p["id"] or p.get("line") not in ("old", "you"):
                continue
            ex = _info.get(p["id"], {})  # you 只出在台账线上，常驻/总管全停是 idle，天然不进列表
            # 停了多久：优先 transcript 最后写入（重启不归零），没有再用防抖起点
            mins = int((time.time() - p["mt"]) // 60) if p.get("mt") else int((now - ex["since"]) // 60) if "since" in ex else None
            rows.append({"line": p["line"], "target": ex.get("target", p["id"]), "id": p["id"], "name": p.get("name") or p["id"],
                         "min": mins, "shell_min": ex.get("shell_min"), "sum": p.get("sum") or "",
                         "tag": p.get("line_tag") or "normal", "hub": p.get("hub") or "work",
                         "tid": (p.get("line_ident") or ["", ""])[0], "created": (p.get("line_ident") or ["", ""])[1]})
    # 同一层里：弹框在前 -> 工作在个人前 -> 刚停的在前
    return sorted(rows, key=lambda r: (layer(r), r["line"] != "old", r["hub"] != "work",
                                       r["min"] if r["min"] is not None else 1 << 30))
