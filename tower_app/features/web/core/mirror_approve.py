"""mirror_approve.py — iPad 镜像的「等确认」卡片：会话 blocked 时读屏解析确认框（问题 + 编号选项），
点选项经 `herdr pane send-keys` 发数字，预览题补 Enter。解析是纯函数；点击时重新读屏重新确认，对不上就 409。"""
import re, subprocess, textwrap, threading, time
from collections import OrderedDict

import tower_app.features.web.chat.mirror_draft as mirror_draft

import tower_app.features.web.chat.mirror_askq as askq
import tower_app.features.web.chat.mirror_askq_drive as drive
import tower_app.features.sessions.ai as ai
from tower_app.features.web.core.mirror_mask import display

BLOCKED = "等确认"  # sessions() 里 blocked 状态的显示文字
OPT = re.compile(r"^\s*(?:[❯›>▶➤]\s*)?(\d)\.\s+(\S.*?)\s*$")
OPT_ALT = re.compile(r"^\s*(?:[❯›>▶➤]\s*)?(\d)(?:\.\s+|\s{2,}|\s+(?=(?:Yes|No|Allow|Deny|Approve|Reject|Cancel|Submit|Always|Once)\b))(\S.*?)\s*$")
RULE = re.compile(r"^[\s─━═\-_╭╮╰╯┌┐└┘]{6,}$")
BOXCH = re.compile(r"^\s*[│┃|]|[│┃|]\s*$")  # 只去框线，保留缩进（选项说明靠缩进之外的位置区分）
NO = re.compile(r"^no\b", re.I)
YES = re.compile(r"^(?:yes|allow|approve)\b", re.I)
PERM_Q = re.compile(r"(?:Do you want to (?:proceed|make|create|allow|run|edit|delete|use)|Would you like to run|Allow (?:this|once))", re.I)
PERM_FOOT = re.compile(r"(?:esc to cancel|press enter|to confirm|to navigate|to select|tab to amend)", re.I)
CHK = re.compile(r"^\[([ ✔✓xX☒])\]\s+(.*)$")  # AskUserQuestion 多选行的复选框
REVIEW_TOP = re.compile(r"^Ask\b[^\n]*\bSubmit\s*\n\s*")  # 2.1.357 起确认页没有「Review your answers」，只剩顶上这排页签
PREV = re.compile(r"\s*[┌│├└].*$")  # 预览框可紧贴选项；数字键只移光标，要补 Enter
TYPE = drive.TYPE  # 要打字的选项，不能靠数字键选


def _run(lines, idx, pat=OPT):
    """idx 里最后一个选项往上凑 n..1（中间允许夹说明行/空行/横线，间隔 ≤8 行），凑不齐返回 None。"""
    run = [idx[-1]]
    while int(pat.match(lines[run[-1]]).group(1)) > 1:
        prev = next((i for i in reversed(idx) if i < run[-1]), None)
        want = int(pat.match(lines[run[-1]]).group(1)) - 1
        if prev is None or run[-1] - prev > 9 or int(pat.match(lines[prev]).group(1)) != want:
            return None
        run.append(prev)
    return run[::-1]


def _match_run(lines):
    """同时尝试带点号与无点号审批选项，取最靠底部的一组（同位置优先带点号）。-> (run, pat)"""
    best = None
    for rank, pat in enumerate((OPT, OPT_ALT)):
        idx = [i for i, ln in enumerate(lines) if pat.match(ln)]
        run = _run(lines, idx, pat) if idx else None
        if run and len(run) >= 2:
            cand = (run[-1], -rank, run, pat)
            if best is None or cand[:2] > best[:2]:
                best = cand
    return (best[2], best[3]) if best else (None, OPT)


def _desc(lines, i, stop):
    """选项 i 下面到 stop 之间的说明行拼成一句；最后一个选项（stop=None）只认紧跟的缩进行。"""
    out = []
    for ln in lines[i + 1:stop]:
        if not ln.strip() or RULE.match(ln):
            if stop is None:
                break
            continue
        if stop is None and len(ln) - len(ln.lstrip()) < 4:
            break
        out.append(ln.strip())
    return " ".join(out)[:200]


def parse_prompt(screen):
    """屏幕文字 -> {"q": 问题, "opts": [{"n","t","no"[,"d","type"]}]}；找不到至少两个从 1 起连续编号的选项返回 None。
    选项之间的说明行（AskUserQuestion）记进 d。"""
    raw = (screen or "").splitlines()
    prev = any((OPT.match(ln) or OPT_ALT.match(ln)) and "┌" in ln for ln in raw)
    lines = [BOXCH.sub("", PREV.sub("", ln) if prev else ln).rstrip()
             if not (prev and ln.lstrip().startswith("Notes:")) else "" for ln in raw]  # 去预览框和 Notes，保留左侧选项
    run, pat = _match_run(lines)
    if not run:
        return None
    opts = []
    for k, i in enumerate(run):
        n, t = pat.match(lines[i]).groups()
        d = _desc(lines, i, run[k + 1] if k + 1 < len(run) else None)
        box = CHK.match(t)
        t = box.group(2) if box else t
        opts.append({"n": int(n), "t": t, "no": bool(NO.match(t)), **({"d": d} if d else {}), **({"type": True} if TYPE.match(t) else {}),
                     **({"on": box.group(1) != " "} if box else {})})
    q = []
    for ln in reversed(lines[max(0, run[0] - 14):run[0]]):
        if RULE.match(ln):
            break
        q.append(ln.strip())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(reversed(q)).strip())
    return {"q": text[:600], "opts": opts, **({"multi": True} if any("on" in o for o in opts) else {}), **({"preview": True} if prev else {})}


HEAD = re.compile(r"^([A-Z][\w ]{0,30}?) (?:command|file|operation|tool use)$", re.I)


def split_q(q):
    """确认框问题文字（支持首行「Bash command」+ 命令块 + 问句，或问句在首行 +「Bash command」+ 命令块）->
    {"tool","cmd","ask"}；认不出这个格式返回 {}（页面退回只显示问题文字）。"""
    paras = [p for p in re.split(r"\n[ \t]*\n", (q or "").strip()) if p.strip()]
    if len(paras) < 3:
        return {}
    m = HEAD.match(paras[0].strip())
    if m:
        cmd = "\n\n".join(textwrap.dedent(p).strip("\n") for p in paras[1:-1]).strip()
        return {"tool": m.group(1), "cmd": cmd, "ask": paras[-1].strip()} if cmd else {}
    m2 = HEAD.match(paras[1].strip())
    if m2 and paras[0].strip().endswith("?"):
        cmd = "\n\n".join(textwrap.dedent(p).strip("\n") for p in paras[2:]).strip()
        return {"tool": m2.group(1), "cmd": cmd, "ask": paras[0].strip()} if cmd else {}
    return {}


SCREEN_TTL, SCREEN_LIMIT = 5, 128
_screen_cache = OrderedDict()
_screen_guard = threading.Lock()


PEEK_WAIT = 0.5  # 秒


def _screen_key(pane_id, binding):
    """旧调用仍用裸 pane id 做键；带 binding 的键为 (pane_id, binding)，共用同一个 OrderedDict。"""
    return pane_id if binding is None else (pane_id, binding)


def _screen_keys(pane_id):
    return [k for k in list(_screen_cache) if k == pane_id or (isinstance(k, tuple) and k and k[0] == pane_id)]


def invalidate_screen(pane_id):
    with _screen_guard:
        for k in _screen_keys(pane_id):
            _screen_cache.pop(k, None)


def read_screen(pane_id, *, cached=False, timeout=10, binding=None):
    """展示允许短缓存；动作默认 fresh。共用 pane 锁防止并发重复读同一帧。
    binding 为不可变指纹（如 (runtime, sid, terminal_id)）时按 (pane_id, binding) 隔离缓存；默认行为不变。"""
    key = _screen_key(pane_id, binding)
    lock = mirror_draft.pane_lock(pane_id)
    # 刷新会话列表时拿着刷新锁来读屏，而发消息、切模型是拿着窗格锁去等刷新锁：展示用的只等一小会儿，等不到就用上一帧，否则两边互等、整站卡死
    if not lock.acquire(timeout=PEEK_WAIT if cached else -1):
        with _screen_guard:
            return (_screen_cache.get(key) or (0, None))[1]
    try:
        with _screen_guard:
            hit = _screen_cache.get(key)
            if cached and hit and time.monotonic() - hit[0] < SCREEN_TTL:
                _screen_cache.move_to_end(key)
                return hit[1]
        try:
            r = subprocess.run(["herdr", "pane", "read", pane_id, "--source", "visible"], capture_output=True, text=True, timeout=timeout)
            screen = r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            screen = None
        with _screen_guard:
            _screen_cache[key] = (time.monotonic(), screen)
            _screen_cache.move_to_end(key)
            while len(_screen_cache) > SCREEN_LIMIT:
                _screen_cache.popitem(last=False)
        return screen
    finally:
        lock.release()


def _is_review(screen):
    lines = {askq.norm(ln) for ln in (screen or "").splitlines()}
    c = parse_prompt(screen) if {"Review your answers", "Ready to submit your answers?"} <= lines else None
    return bool(c and [o["n"] for o in c["opts"]] == [1, 2] and askq.norm(c["opts"][0]["t"] + " " + c["opts"][0].get("d", "")) == "Submit answers")


def _waiting_permission(screen):
    """屏幕底部正挂着权限确认框（如 Do you want to proceed? / Yes / No）时返回 True；旧输出或普通列表返回 False。"""
    trimmed = drive.trim(screen)
    if not trimmed:
        return False
    lines = [BOXCH.sub("", ln).rstrip() for ln in trimmed.splitlines()]
    run, _ = _match_run(lines)
    if not run:
        return False
    for ln in lines[run[-1] + 1:]:
        s = ln.strip()
        if not s or RULE.match(ln) or PERM_FOOT.search(s):
            continue
        if len(ln) - len(ln.lstrip()) >= 4 and not s.startswith(("❯", "›", ">")):
            continue
        return False  # 选项下方已有新提示符或正文，说明是历史残留
    c = parse_prompt(trimmed)
    if not c or not c.get("opts"):
        return False
    has_q = bool(PERM_Q.search(c.get("q") or ""))
    has_yn = bool(YES.match(c["opts"][0]["t"]) and any(o.get("no") for o in c["opts"][1:]) and (c.get("q") or "").strip())
    return has_q or has_yn


def waiting_ask(pane):
    """herdr 漏报 blocked 时，以未答题或未闭合工具调用 + 屏幕底部权限确认框交叉确认；无待办时不读屏，旧输出不算。"""
    if ai.can(pane, "question"):
        return ai.call(pane, "asking", pane, read_screen(pane["id"], cached=True))
    has_asks = ai.fact(pane, "ASKS", False)
    if not has_asks:
        return False
    qs = askq.pending(pane)
    tool = None if qs else askq.pending_tool(pane)
    if not qs and not tool:
        return False
    screen = read_screen(pane["id"], cached=True)
    if qs:
        if _is_review(screen):  # 选完卡在「Submit answers」确认页：herdr 常报 idle，页脚也不一定是 Enter to select
            return True
        if not drive.shown(screen):
            return False
        q = (drive.view(screen) or {}).get("q") or (parse_prompt(drive.trim(screen)) or {}).get("q")
        return bool(q and askq.pick(qs, q)[1])
    return _waiting_permission(screen)


def _build(pane, screen):
    """屏幕 + transcript -> 未打码的确认卡数据；选择题优先用 transcript 的题目和说明。"""
    own_ok = drive.claude(pane) and drive.view(screen) is not None  # 只有 Claude 的提问框实测过怎么自己写；别家的、权限确认框里有类似选项也不给输入框
    screen = drive.trim(screen)
    parsed = parse_prompt(screen)
    lines = {askq.norm(ln) for ln in (screen or "").splitlines()}
    markers = {"Review your answers", "Ready to submit your answers?"}
    context = {askq.norm(ln) for ln in parsed["q"].splitlines()} if parsed else lines
    qid, qs = askq.pending(pane, with_id=True) or (None, None)
    if markers & context:
        # 摘要仍含原问题，不能再套 pending 题目；选项换行时后半句会被解析成说明。
        opts = (parsed or {}).get("opts", [])
        if markers <= lines and len(opts) == 2 and [o["n"] for o in opts] == [1, 2] \
                and askq.norm(opts[0]["t"] + " " + opts[0].get("d", "")) == "Submit answers" and opts[1]["t"] == "Cancel":
            return {"q": parsed["q"], "opts": [{"n": 1, "t": "Submit answers", "no": False},
                                               {"n": 2, "t": "Cancel", "no": False}], "review": True, **({"id": qid} if qid else {})}
        return {"q": "", "opts": [], **({"id": qid} if qid else {})}  # 不完整的 review 屏不猜按钮，也不回退旧题目
    if parsed and own_ok and any(o.get("type") for o in parsed["opts"]):
        parsed["free"] = True
    if parsed and parsed.get("multi"):  # 屏幕上的多选：去掉「Type something / Chat about this」，只留真选项
        parsed["opts"] = [o for o in parsed["opts"] if not o.get("type") and not o["t"].startswith("Chat about")]
    if markers & lines:
        screen = parsed["q"]  # review 已是上方旧输出，只用当前问题匹配，避免认到旧摘要里的题。
    c = askq.card(qs, screen, parsed, own_ok) if qs else None
    if qs and not c and parsed and [o["t"] for o in parsed["opts"]] == ["Submit answers", "Cancel"] and REVIEW_TOP.match(parsed["q"]):
        c = {**parsed, "q": REVIEW_TOP.sub("", parsed["q"]), "review": True}
    if c and qid:
        c["id"] = qid  # 同文案的新提问也有不同身份，不能被前端当作已提交的旧卡。
    return c or parsed or {"q": "", "opts": []}


def _mask_opts(opts):
    return [{**o, "t": display(o["t"]), **({"d": display(o["d"])} if o.get("d") else {})} for o in opts]


UNREAD = {"q": "", "opts": []}  # 页面显示「到 Mac 上处理」
LOST = "这个工具不能从网页选，请到终端里操作"


def card(pane):
    """pane dict -> 确认卡数据；不在等确认返回 None；读不出选项给 {"q": "", "opts": []}（页面显示「到 Mac 上处理」）。"""
    if pane.get("status") != BLOCKED:
        return None
    c = ai.call(pane, "question", pane) if ai.can(pane, "question") else UNREAD if ai.foreign(pane) else _build(pane, read_screen(pane["id"]))
    x = split_q(c["q"])
    return {**c, "q": display(c["q"]), "opts": _mask_opts(c["opts"]), **{k: display(v) for k, v in x.items()},
            **({"qs": [{**z, "q": display(z["q"]), "opts": _mask_opts(z["opts"])} for z in c["qs"]]} if c.get("qs") else {})}


def choose(pane, n, want=None):
    """点选项：重新读屏确认仍在等确认、选项 n 存在且它的文字确实在屏幕上，才发数字键 -> (状态码, 说明)。
    接入插件自己给题目的，屏上只要还是提问界面即可；发完也由它确认已答。
    want=(题目编号, 选项文字)：不在这条会话页面上点的要带，现在弹的不是那道题（比如换成了权限确认）就不按。"""
    if type(n) is not int or not 1 <= n <= 9:
        return 400, "选项不合法"
    if not pane or pane.get("status") != BLOCKED:
        return 409, "确认框已变，刷新再看"
    own = ai.can(pane, "question")
    if not own and ai.foreign(pane):
        return 403, ai.no_stop(pane) if ai.lost(pane) else LOST
    screen = read_screen(pane["id"]) if pane and pane.get("status") == BLOCKED else None
    if own:
        if not ai.call(pane, "ask_screen", screen):
            return 409, "确认框已变，刷新再看"
        c = ai.call(pane, "question", pane)
        if c.get("qs"):   # 一次问多道：点单题只发一个键会停在下一题，必须整卷提交
            return 409, "这道是多题问答，请每道都选好再提交"
        if not ai.call(pane, "shows", screen, c):   # 屏幕上是另一道题时不发键，免得点错位置
            return 409, "屏幕上不是这道题，刷新再看"
    else:
        c = _build(pane, screen) if screen else {"opts": []}
    if c.get("multi"):
        return 409, "多选题请勾选后点提交"
    o = next((o for o in c["opts"] if o["n"] == n), None)
    if not o or askq.solid(o["t"])[:24] not in askq.solid(screen):
        return 409, "确认框已变，刷新再看"
    if want and want != (c.get("id"), display(o["t"])):
        return 409, "确认框已变，刷新再看"
    if o.get("type"):
        return 409, "这一项要自己写，写好再发" if c.get("free") else "这个选项要打字，请到终端里写"
    if drive.claude(pane) and drive.view(screen):
        with mirror_draft.pane_lock(pane["id"]):
            try:
                return drive.pick(drive.Form(pane["id"], lambda: read_screen(pane["id"])), c, n, bool((parse_prompt(screen) or {}).get("preview")))
            except drive.Stop as e:
                return e.args
    try:
        keys = [str(n)] + ([] if own else (["Enter"] if (parse_prompt(screen) or {}).get("preview") else []))
        r = subprocess.run(["herdr", "pane", "send-keys", pane["id"], *keys], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return 502, "herdr 没响应"
    if r.returncode != 0:
        return 502, "发送失败"
    if own:
        return ai.call(pane, "answered", c)
    return 202, "已选择"
