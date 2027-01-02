"""mirror_list.py — 会话列表（iPad 左栏 / 手机抽屉）：置顶的单独一组排最前，其余照 herdr priority 排序平铺：等确认、在跑、做完、空闲，同档最近有动静的在前。"""
import html, re
from tower_app.features.web.core import fail_log, mirror_plugins
from tower_app.features.web.core.mirror_approve import BLOCKED
from tower_app.features.web.home.mirror_agent_icons import icon
import tower_app.features.web.home.mirror_tiers as tiers
import tower_app.features.web.home.mirror_category as cat
import tower_app.features.web.home.line_status as ls
import tower_app.features.web.home.mirror_priority as prio
import tower_app.features.web.home.mirror_idle as idle
import tower_app.features.web.home.mirror_autosort as autosort
import tower_app.features.web.home.mirror_session_seen as seen
import tower_app.features.web.home.mirror_ui_hub as hub_ui
import tower_app.features.web.chat.mirror_ui_waitlist as wl
from urllib.parse import quote

PINNED = "置顶"
RANK = {"等确认": 0, "在跑": 1, "做完": 2}  # 其余（空闲、不在）都排 3
KID = {"you": 0, "old": 1, "run": 2, "back": 3}  # 折叠子会话的提醒优先级：等你拍 > 等你点选 > 在跑 > 后台运行中；等别人/空闲不提醒
KID_LABEL = {**{k: name for k, name, _ in tiers.TIERS}, "old": "等你点选", "back": ls.BG_LABEL}
KID_VAR = {"back": "oth"}  # 「后台运行中」用现有蓝色 token --oth
UTAG = {"urgent": "急", "later": "稍后"}  # 普通不显示标签


def _list_marks():
    marks = {}
    for _, got in mirror_plugins.ask_all("chat.list_marks"):
        if isinstance(got, dict):
            for pid, frag in got.items():
                if frag:
                    marks.setdefault(pid, []).append(frag)
    return marks
UICON = {k: wl._SVG.format(wl._PATH[k]) for k in UTAG}  # 与「待你指示」同一套 Lucide 图标，内联（左栏不一定有 sprite）
PIN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3h6l-1 6 3 3v2H7v-2l3-3zM12 14v7"/></svg>'


def notice(p):
    return "会话 ID 未就绪" if p.get("identity_pending") else "归属失效" if p.get("parent_invalid") else ""


def _key(p):
    """全部会话排序键：正常会话在前、建议休眠沉底；同组内「#数字[字母]」先按数字升序、同数字无字母在前再按字母（#2 < #2A < #3，#10 在 #9 后）；其后「#纯字母」按字母升序；没编号的常驻会话排最后，之间按 RANK 再按最近动静。"""
    sug = 1 if p.get("sleep_suggested") else 0
    m = re.match(r"#(\d+)([A-Za-z]?)(?![0-9A-Za-z])", p["name"])
    if m:
        return (sug, 0, int(m.group(1)), m.group(2).upper(), 0, 0)
    m = re.match(r"#([A-Za-z]+)(?![0-9A-Za-z])", p["name"])
    if m:
        return (sug, 1, len(m.group(1)), m.group(1).upper(), 0, 0)
    return (sug, 2, 0, "", RANK.get(p["status"], 3), -(p.get("mt") or 0))


def _nest(rows):
    """有 owner 的独立 Codex 紧跟在开它的会话下方；owner 不在本组就保持原位。"""
    ids = {p["id"] for p in rows}
    kids = {}
    for p in rows:
        if p.get("owner") in ids and p["owner"] != p["id"]:
            kids.setdefault(p["owner"], []).append(p)
    out, seen = [], set()

    def visit(p, depth=0):
        if p["id"] in seen:
            return
        seen.add(p["id"])
        p["nested"] = depth > 0
        p["parent_depth"] = depth
        out.append(p)
        for child in kids.get(p["id"], []):
            visit(child, depth + 1)

    for p in rows:
        if p.get("owner") not in ids or p["owner"] == p["id"]:
            visit(p)
    for p in rows:  # 坏图兜底只列一次，不丢行。
        visit(p)
    return out


def arrange(groups, pins=()):
    """[(space, [pane])] -> 先「置顶」（按置顶顺序），其余跨 space 平铺成一组（组名空），按 _key 排。pane 已不在的置顶忽略。"""
    by = {p["id"]: {**p, "space": s} for s, ps in groups for p in ps}
    top = [by[i] for i in dict.fromkeys(pins) if i in by]
    ids = {p["id"] for p in top}
    rest = sorted((p for p in by.values() if p["id"] not in ids), key=_key)
    # 置顶会话开的独立 Codex（自己没置顶）跟到该置顶行下方，其余在未置顶区内嵌套
    pk = [p for p in rest if p.get("owner") in ids and p["owner"] != p["id"]]
    if pk:
        rest = [p for p in rest if p not in pk]
        top = [q for p in top for q in [p] + [dict(k, nested=True) for k in pk if k["owner"] == p["id"]]]
    rest = _nest(rest)
    return ([(PINNED, top)] if top else []) + ([("全部会话" if top else "", rest)] if rest else [])  # 有置顶才给下面加小标题


def _base_indicator(p, state=None):
    if p.get("status") == BLOCKED:
        return "var(--old)", "等你点选"
    labels = {k: name for k, name, _ in tiers.TIERS}
    return (f"var(--{state})", labels[state]) if state else (p.get("color", "#8b8d98"), p["status"])


def indicator(p, state=None):
    """整条线状态（line_status）优先，侧栏、标题、看板同一色；没算过线状态的（如未就绪 pane）走旧判定。"""
    if p.get("line"):
        return (ls.BG_COLOR if p.get("line_bg") else f"var(--{p['line']})"), p["line_label"]
    return _base_indicator(p, state)


def _own_indicator(p, state=None):
    """会话列表行点只看这个 pane 自己的状态：弹框红、自己在跑绿、持有后台指令蓝、自己是停下等你的线根橙，其余灰；不跟着子会话变绿。"""
    if not p.get("line"):  # 没算过整线状态的（如未就绪 pane）走旧判定
        return _base_indicator(p, state)
    if p.get("status") == BLOCKED:
        return "var(--old)", "等你点选"
    if p.get("status") == "在跑":
        return "var(--run)", "在跑"
    if p.get("own_bg"):
        return ls.BG_COLOR, ls.BG_LABEL
    if p.get("line") == "you" and p.get("line_root") == p["id"]:
        return "var(--you)", "待你指示"
    return "var(--idle)", "空闲"


def dot(p, state=None, show_title=True, own=False):
    color, label = map(html.escape, (_own_indicator if own else indicator)(p, state))
    title = f' title="{label}"' if show_title else ""
    if icon(p.get("agent")):
        kind = p["agent"]
        return f'<span class="dot" data-k="{kind}" style="background:{color}" role="img"{title} aria-label="{label}"></span>'
    return f'<span class="dot" style="background:{color}" role="img"{title} aria-label="{label}"></span>'


def sw(pane, title=""):
    why = notice(pane)
    small = f'<span class="sub" id="swst">{html.escape(why)}</span>' if why else ""
    return f'{dot(pane, show_title=False)}<span class="swt">{title}{small}</span>'


unread = seen.unread  # 未读判定跟着已看快照放一块，列表只管算状态和渲染


def side(groups, selected, pins=()):
    # 与看板相同：基础分档后补齐常驻状态，再取四栏键和标题。顶上那块（机器人）放了哪些窗口，下面就不重复列，置顶的也一样。
    groups = [(space, [p for p in ps if p.get("hub") != cat.ASIDE]) for space, ps in groups]
    items = prio.build(groups)
    top = mirror_plugins.ask("chat.list_top", groups, {it["id"]: it for it in items}, default={}, safe=True) or {}
    taken = top.get("panes") or ()
    groups = [(space, [p for p in ps if p["id"] not in taken]) for space, ps in groups]
    groups = [(space, ps) for space, ps in groups if ps]
    states = {it["id"]: tiers.key(dict(it, tier=tiers.qtier(it))) for it in items}
    states.update({p["id"]: p["line"] for _, ps in groups for p in ps if p.get("line")})
    byhub = {key: [(space, [p for p in ps if p.get("hub", "work") == key])
                   for space, ps in groups] for key, _ in hub_ui.HUBS}
    waiting = {key for key, _ in hub_ui.HUBS for _, ps in byhub[key] for p in ps
               if indicator(p, states[p["id"]])[0] == "var(--you)"} | set(top.get("waiting") or ())
    tail_html, parked_count = "", 0
    for _, got in mirror_plugins.ask_all("chat.list_tail"):
        if isinstance(got, dict):
            tail_html += str(got.get("html") or "")
            tab = got.get("tab")
            if isinstance(tab, (tuple, list)) and len(tab) >= 3 and tab[0] == "parked":
                parked_count += int(tab[2] or 0)
    marks = _unread_map(groups, selected, states)
    list_marks = _list_marks()
    return (hub_ui.tabs(byhub, waiting, parked_count) + (top.get("html") or "")
            + _rows(groups, selected, pins, states, marks, fold=True, list_marks=list_marks) + tail_html)


def panes(groups):
    """当前所有活会话 id（含折叠的嵌套子会话，不含停放）：原生端据此清已消失会话的标签分组，不能从侧栏 DOM 取。
    只展平已算好的 groups，不碰 herdr/磁盘。"""
    return [p["id"] for _, ps in groups for p in ps]


def kid_dot(states):
    """折叠子会话里最要紧的那个状态：有就在父行上点一个小圆点（颜色/措辞同父行与看板），没有任何提醒时返回空串，外观不变。"""
    keys = [k for k in states if k in KID]
    if not keys:
        return ""
    key = min(keys, key=KID.get)
    label = html.escape(f"子会话：{KID_LABEL[key]}")
    return f'<span class="dot kid" style="background:var(--{KID_VAR.get(key, key)})" role="img" aria-label="{label}"></span>'


def kid_state(p, states):
    """一条折叠子会话该给父行带什么提醒：只看它自己的状态——确认框红、自己在跑绿、持有后台指令蓝、自己整线停着等你是橙，其余不提醒。"""
    if p.get("status") == BLOCKED:
        return "old"
    if p.get("status") == "在跑":
        return "run"
    if p.get("own_bg"):
        return "back"
    if p.get("line") == "you" and p.get("line_root") == p["id"]:  # 自己就是一条停着等你的线
        return "you"
    if p.get("line"):  # 算过整线状态：停着的成员只看自己，不继承整线
        return ""
    state = states.get(p["id"])
    if state == "run" and p.get("line_bg"):  # 自己就是一条线、且只剩后台指令
        return "back"
    return state if state in KID else ""


def _share_key(pane):
    if not pane.get('sid') or pane.get('identity_pending'):
        return ''
    from tower_app.features.sessions.session_key import identity  # 与发送回执同式
    return f' data-share-key="{identity(pane)}"'


def subagent_icons(kids, states, builtin="", selected=""):
    """父会话第二行显示折叠子会话的 runtime 图标和各自状态；builtin 是内置 subagent 图标，并进同一容器挨着排。
    每个子图标套一层带 data-sub 的稳定外层，前端据此原位高亮当前选中的子会话，不改变列表行结构。"""
    if not kids and not builtin:
        return ""
    state_style = {"you": ("you", "等你拍"), "run": ("run", "在跑"), "old": ("old", "等你点选"), "back": ("oth", ls.BG_LABEL)}
    icons = []
    for child in kids:
        key, label = state_style.get(kid_state(child, states), ("idle", child.get("status", "空闲")))
        runtime = str(child.get("agent") or "未知运行时")
        base = html.escape(f'{child["name"]} · {runtime}', quote=True)
        title = f'{base} · {html.escape(label, quote=True)}'
        kind = runtime if runtime in {"claude", "codex", "opencode", "pi", "agy"} else "generic"
        cid = str(child.get("id") or "")
        on = bool(cid) and cid == selected
        name = html.escape(str(child.get("name") or ""), quote=True)
        icons.append(f'<span class="subw{" subsel" if on else ""}" data-sub="{html.escape(cid, quote=True)}" data-sub-name="{name}"{" aria-current=\"true\"" if on else ""}{_share_key(child)}><span class="dot" data-k="{kind}" style="background:var(--{key})" role="img" title="{base}" aria-label="{title}"></span></span>')
    return f'<span class="subagents" aria-label="子会话">{builtin}{"".join(icons)}</span>'


def builtin_icons(subs, kind="claude"):
    """内置 subagent（Agent/invoke_subagent 工具后台派出、没有 pane）的在跑图标：沿用父 runtime 图标和「在跑」绿色，跑完字段空就消失。"""
    if not subs:
        return ""
    k = kind if kind in {"claude", "agy"} else "claude"
    icons = []
    for a in subs:
        base = html.escape(" · ".join(x for x in ("内置 subagent", a.get("model"), a.get("desc")) if x), quote=True)
        icons.append(f'<span class="dot" data-k="{k}" style="background:var(--run)" role="img" title="{base}" aria-label="{base} · 在跑"></span>')
    return "".join(icons)


def _unread_map(groups, selected, states=()):
    """按会话判未读；首次见到的在锁内合并写一次（只补自己的键，不覆盖别人刚写的），不逐个写。"""
    rows = [p for _, ps in groups for p in ps]
    marks = set()

    def judge(known):
        marks.clear()  # 就地补首次见到的键，update 负责裁上限并整份写回最新快照
        marks.update(p["id"] for p in rows if unread(p, selected, known, states.get(p["id"]) if states else None))

    seen.update(judge)
    return marks


def _split_title(name):
    match = re.match(r"^#(\d+[A-Za-z]?|[A-Za-z]+)(?![0-9A-Za-z])\s+(.+)$", name)
    if match and match.group(2).strip():
        return f"#{match.group(1)}", match.group(2).strip()
    return "", name


def _notifications(groups):
    """桌面通知默认开，只标关掉的；组长关了整条线都算关（由通知插件提供）。"""
    return mirror_plugins.ask("notify.list_state", groups, default={}, safe=True) or {}


def _row(p, selected, pins, states, kids=(), kid_states=(), kid_agents=(), marks=(), list_marks=None, notifications=None):
    state = states[p["id"]]
    hot = p["id"] in marks
    cls = ' class="sel"' if p["id"] == selected else ' class="unread"' if hot else ""
    on = p["id"] in pins
    tag = "".join((list_marks or {}).get(p["id"], ()))
    utag = p.get("line_tag") if p.get("line_tag") in UTAG else ""
    urgency = f'<i class="ct ut {utag}" role="img" title="{UTAG[utag]}" aria-label="{UTAG[utag]}">{UICON[utag]}</i>' if utag else ""
    builtin = p.get("builtin_subs") or ()
    code, title_text = _split_title(p["name"])
    status = notice(p)
    root, bell = (notifications or {}).get(p['id'], (None, ''))
    sleep_mark = (
        f'<i class="ct sl-mark" role="img" title="休眠中" aria-label="休眠中">{idle.SLEEP_SVG}</i>'
        if p.get("sleeping") else
        f'<i class="ct sl-mark sl-sug-mark" role="img" title="建议休眠" aria-label="建议休眠">{idle.SLEEP_SVG}</i>'
        if p.get("sleep_suggested") else ""
    )
    has_second = bool(code or kid_agents or builtin or tag or urgency or status or bell or sleep_mark)
    small = f"<small>{html.escape(status)}</small>" if status else ""
    ident = p.get("line_ident") or ("", "")
    lpane = p.get("line_root") or p["id"]
    menu = (f' data-tag="{p.get("line_tag") or "normal"}" data-lpane="{html.escape(lpane)}"'
            + (f' data-id="{html.escape(ident[0])}" data-created="{html.escape(ident[1])}"' if ident[0] else ""))  # 右键改名/标急/换分组；无台账线也带 data-lpane/data-tag
    you = ' data-you' if _own_indicator(p, state)[0] in ("var(--you)", "var(--old)") else ""  # 轮到用户处理：「急」火苗只在这时亮红
    depth = min(p.get("parent_depth", 1), 12) if p.get("nested") else 0
    hidden = " · ".join(x for x in (p["name"] if code else "", p.get("space"), p.get("sum"), *kids) if x)  # 原完整名、副行文字和折叠的子会话名，仅供搜索
    kc = f'<i class="kc" title="{len(kids)} 个子会话，在会话页输入框下方查看">{len(kids)} 子</i>' if kids and not kid_agents else ""
    stuck = f'<i class="stk" title="{html.escape(p["stuck"])}">卡住</i>' if p.get("stuck") else ""
    number = f'<b class="row-no">{html.escape(code)}</b> ' if code else ""  # 别叫 row-id：已装的手机 App 会把它和 .nm 再拼一遍
    title = f'<span class="nm">{number}{html.escape(title_text)}</span>'
    hub_key = p.get("hub", "work")
    hub_badge = (f'<span class="hb-pill" aria-label="归属：{"个人" if hub_key == "personal" else "工作"}">'
                 f'{"个人" if hub_key == "personal" else "工作"}</span>') if not p.get("nested") and hub_key in ("work", "personal") else ""
    if has_second:
        row_end = f'<span class="row-end">{stuck}</span>' if stuck else ""
        title = f'<span class="row-top">{title}{row_end}</span>'
        icons = subagent_icons(kid_agents, states, builtin_icons(builtin, p.get("agent") or ""), selected)
        second = f'<span class="sm row-bottom">{hub_badge}{icons}{kc}{tag}{small}{sleep_mark}{bell}{urgency}</span>'
        tx = f'<span class="tx">{title}{second}</span>'
        tail = ""
    else:
        tx = f'<span class="tx">{title}</span>'
        tail = f'{hub_badge}{stuck}{kid_dot(kid_states)}{kc}'
    rk = autosort.rank(p, state, kid_states)
    meta = autosort.attrs(p, rk, autosort.foldable(rk, p.get("stuck"), bool(kids), bool(p.get("nested")), state))  # 仅供前端「自动」排序，手动模式不读
    menu += _share_key(p)
    if root:
        menu += f' data-notify-root="{html.escape(root)}"'
    grip = '<span class="pin-grip" title="拖动调整置顶顺序" aria-label="拖动调整置顶顺序">⠿</span>' if on else ""
    uw = '<span class="uw" role="img" aria-label="未读" title="未读"></span>' if hot else ""
    tail += uw
    sl_cls = " is-sleeping" if p.get("sleeping") else " is-sleep-sug" if p.get("sleep_suggested") else ""
    return (f'<div class="pr{" pinned" if on else ""}{" sub" if p.get("nested") else ""}{sl_cls}" style="--parent-depth:{depth}"{meta} data-hub="{p.get("hub", "work")}" data-search="{html.escape(hidden)}"><a{cls} data-pid="{html.escape(p["id"])}" data-identity-pending="{1 if p.get('identity_pending') else 0}" href="/s/{quote(p["id"], safe="")}"{menu}{you}>'
            f'{dot(p, state, show_title=False, own=True)}'
            f'{tx}{tail}</a>{grip}'
            f'<button type="button" class="pin" data-pin="{html.escape(p["id"])}" data-on="{0 if on else 1}" aria-label="{"取消置顶" if on else "置顶"}">'
            f'{PIN}<span>{"取消置顶" if on else "置顶"}</span></button></div>')


def _stale(groups, selected, pins, states):
    """换组长留下的旧影子：归属失效、没在跑也没在等你、没置顶没选中、不是子会话也没有子会话，且同归属页签下另有同名且归属有效的行。"""
    rows = [p for _, ps in groups for p in ps]
    ids = {p["id"] for p in rows}
    live = {(p.get("hub", "work"), p["name"]) for p in rows if not p.get("parent_invalid")}
    owners = {p.get("owner") for p in rows}
    return {p["id"] for p in rows if p.get("parent_invalid") and p["status"] not in ("在跑", BLOCKED) and states.get(p["id"]) not in KID
            and (p.get("hub", "work"), p["name"]) in live and p["id"] not in {selected, *pins} and p["id"] not in owners
            and p.get("owner") not in ids}


def _stale_fold(rows, selected, pins, states, marks=(), notifications=None):
    """旧影子折成一个默认收起的「N 个旧会话」，按归属页签各一组（页签和搜索照常过滤）；会话数据不动，未读照常显示。"""
    hubs = {}
    for p in rows:
        hubs.setdefault(p.get("hub", "work"), []).append(p)
    return "".join(f'<details class="stale" data-hub="{html.escape(hub)}"><summary>{len(ps)} 个旧会话</summary>'
                   + "".join(_row(p, selected, pins, states, marks=marks, notifications=notifications) for p in ps) + '</details>'
                   for hub, ps in hubs.items())


def _rows(groups, selected, pins, states, marks=(), fold=False, list_marks=None):
    notifications = _notifications(groups)
    h, stale = [], _stale(groups, selected, pins, states)
    sleeping_all = [p for _, ps in groups for p in ps if p.get("sleeping") and p["id"] not in stale]
    live_groups = [(s, [p for p in ps if not p.get("sleeping")]) for s, ps in groups]
    for space, ps in arrange(live_groups, pins):
        ps = [p for p in ps if p["id"] not in stale]
        if not ps:
            continue
        kids, kmarks, agents, shown = {}, {}, {}, []  # 子会话不占行；选中的子会话在原位高亮子图标
        for p in ps:
            d = p.get("parent_depth", 1) if p.get("nested") else 0
            up = next((q for qd, q in reversed(shown) if qd < d), None) if d else None
            if up:
                kids.setdefault(up["id"], []).append(p["name"])
                agents.setdefault(up["id"], []).append(p)
                if (state := kid_state(p, states)):
                    kmarks.setdefault(up["id"], []).append(state)
            if not up:
                shown.append((d, p))
        parents = {q["id"] for _, q in shown if kids.get(q["id"])}  # 带折叠子会话的父行留在正文，子会话提醒不被藏
        rows = [p for _, p in shown]

        def render(p, kids=kids, agents=agents, kmarks=kmarks):
            return _row(p, selected, pins, states, kids.get(p["id"], ()), kmarks.get(p["id"], []), agents.get(p["id"], ()), marks, list_marks, notifications)

        def emit(title, section_rows):
            if not section_rows:
                return
            if title:
                h.append(f'<h3>{html.escape(title)}</h3>')
            picked = idle.pick(section_rows, states, selected, pins, marks, parents) if fold else []
            hidden = {p["id"] for _, g in idle.by_hub(picked) if len(g) >= idle.MIN_FOLD for p in g}  # 只有一条时折叠省不了地方
            h.extend(render(p) for p in section_rows if p["id"] not in hidden)
            for sub, group in idle.by_hub([p for p in section_rows if p["id"] in hidden]):
                h.append(idle.fold(group, f'{title or space or "all"}:{sub}', render))

        emit(space, rows)
    if sleeping_all:
        def render_sleep(p):
            return _row(p, selected, pins, states, marks=marks, list_marks=list_marks, notifications=notifications)
        for sub, group in idle.by_hub(sleeping_all):
            has_sel = any(p["id"] == selected for p in group)
            h.append(idle.fold(group, f'sleep:{sub}', render_sleep, label="休眠", cls="idlefold sleepfold", open_by_default=has_sel))
    old = [p for _, ps in groups for p in ps if p["id"] in stale]
    return "".join(h) + (_stale_fold(old, selected, pins, states, marks, notifications) if old else "")
