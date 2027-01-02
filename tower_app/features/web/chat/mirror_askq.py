"""mirror_askq.py — 会话卡在 AskUserQuestion 选择题时，从 transcript 取题目与选项（label + 说明），
再和屏幕上的选项合并成确认卡数据。只处理 claude 会话；读不到都返回 None，由 mirror_approve 回落到纯读屏。"""
import copy, json, os, re, threading

import tower_app.features.sessions.ai as ai
import tower_app.features.web.core.mirror_transcript as tr

_PENDING, _LIMIT = {}, 128  # 要大于同时开着的会话数，不然每轮都把所有记录重读一遍
_LOCK = threading.Lock()
OWN = "Type something else"  # 「自己写」那一项；页面上显示成输入框


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def solid(s):
    """只留字：窄窗口会把题目折成几行、每行前面还画竖线，比对前都去掉。"""
    return re.sub(r"[\s│┃]+", "", s or "")


def _cached(pane):
    """读 transcript 并按 (path, mtime, size) 缓存 -> (askq_pair, tool_use) 或 None。"""
    path = tr.transcript_path(pane) if ai.fact(pane, "ASKS", False) else None
    if not path:
        return None
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        with _LOCK:
            if key in _PENDING:
                out = _PENDING.pop(key)
                _PENDING[key] = out
                return copy.deepcopy(out)
        out = _read(path)
        after = os.stat(path)
    except OSError:
        with _LOCK:
            for k in [k for k in _PENDING if k[0] == path]:
                del _PENDING[k]
        return None
    if (after.st_mtime_ns, after.st_size) == key[1:]:
        with _LOCK:
            for k in [k for k in _PENDING if k[0] == path]:
                del _PENDING[k]
            while len(_PENDING) >= _LIMIT:
                del _PENDING[next(iter(_PENDING))]
            _PENDING[key] = out
    return copy.deepcopy(out)


def pending(pane, *, with_id=False):
    """最后一个未答的 questions 列表；with_id 时返回 (tool_use.id, questions)，没有返回 None。"""
    res = _cached(pane)
    out = res[0] if res else None
    return out if with_id or out is None else out[1]


def pending_tool(pane):
    """最后一个未闭合的非 AskUserQuestion tool_use（用于权限审批框漏报 blocked 时的交叉确认），没有返回 None。"""
    res = _cached(pane)
    return res[1] if res else None


def _read(path):
    lines, _ = tr._tail_lines(path)
    raw_objs = []
    for raw in lines:
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        if isinstance(o, dict):
            raw_objs.append(o)
    from tower_app.features.web.core.step_rows import normalize as agy_normalize
    open_ask, open_tool = {}, {}
    for o in agy_normalize(raw_objs):
        c = (o.get("message") or {}).get("content")
        for b in c if isinstance(c, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                tid = b.get("id")
                if b.get("name") == "AskUserQuestion":
                    open_ask[tid] = (b.get("input") or {}).get("questions")
                elif tid:
                    open_tool[tid] = {"id": tid, "name": b.get("name") or ""}
            elif b.get("type") == "tool_result":
                tid = b.get("tool_use_id")
                open_ask.pop(tid, None)
                open_tool.pop(tid, None)
    qs = [(i, v) for i, v in open_ask.items() if isinstance(v, list) and v and isinstance(v[0], dict)]
    tools = list(open_tool.values())
    return (qs[-1] if qs else None, tools[-1] if tools else None)


def pick(qs, screen):
    """多个问题时看屏幕上现在是哪一个：先认问题文字，再认 header，认不出取第一个。-> (问题, 屏幕上认到了吗)"""
    s = solid(screen)
    for key in ("question", "header"):
        for q in qs:
            t = solid(q.get(key))
            if t and t[:30] in s:
                return q, True
    return qs[0], False


def _opts(q):
    return [{"n": i, "t": str(o.get("label") or ""), "no": False, **({"d": str(o["description"])} if o.get("description") else {})}
            for i, o in enumerate((o for o in q.get("options") or [] if isinstance(o, dict)), 1)]


def _free(q, ok):
    return {"free": True} if ok and not any(isinstance(o, dict) and o.get("preview") for o in q.get("options") or []) else {}


def card(qs, screen, parsed, own_ok=True):
    """transcript 的题目 + 屏幕多出来的选项（Type something / Chat about this）-> {"q","opts"[,"multi","qs","cur"]}。
    多选题只留真选项并标 multi；多于一题时 qs 带全部题目、cur 是屏幕上现在这一题的序号。free = 这题能自己写回答（带预览图的题没有这一项；own_ok=False 的客户端一律不给）。
    parsed 有选项而屏幕上认不出这道题（或已到「Submit answers」确认页）时返回 None（别把过期的题盖在别的确认框上）。"""
    box = solid((parsed or {}).get("q"))  # 先看提问框里是哪一题：上面的旧输出可能原样引用过别的题
    here = [q for q in qs if box and solid(q.get("question"))[:30] in box]
    q, seen = (here[0], True) if len(here) == 1 else pick(qs, screen)
    if parsed and (not seen or parsed["opts"][0]["t"].startswith("Submit answers")):
        return None
    c = {"q": str(q.get("question") or ""), "opts": _opts(q), **_free(q, own_ok)}
    if q.get("multiSelect"):
        c["multi"] = True
    else:
        own = len(c["opts"]) + 1
        for o in (parsed or {}).get("opts", []):
            if o["n"] == own and own_ok and not o.get("type") and not o["t"].startswith("Chat about"):
                o = {"n": own, "t": OWN, "no": False, "type": True}  # 终端里已经打了字时，那一项显示的是打的字
            if o["n"] >= own:
                c["opts"].append(o)
    if len(qs) > 1:
        c["qs"] = [{"q": str(x.get("question") or ""), "multi": bool(x.get("multiSelect")), "opts": _opts(x), **_free(x, own_ok)} for x in qs]
        c["cur"] = qs.index(q)
    return c
