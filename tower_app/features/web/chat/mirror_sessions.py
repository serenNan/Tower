"""mirror_sessions.py — iPad 镜像的「会话」页：左栏按 space 列会话，右栏看该会话的对话气泡（只含对话文字）。
herdr 取 pane/workspace（复用 herdr_cli 的 _herdr）；claude 读 ~/.claude/projects/*/<sid>.jsonl，
codex 读 ~/.codex/sessions/*/*/*/rollout-*-<sid>.jsonl，只读文件末尾。路径常量调用时读环境变量。
各家 AI 工具的读法见 sessions/ai.py；/sessions/new 由 mirror_new_session 处理。"""
import copy, hashlib, html, json, os, re, subprocess, sys, threading, time
from urllib.parse import quote

from tower_app.features.web.core import fail_log
import tower_app.features.web.chat.awaiting_done as awaiting_done
import tower_app.features.web.chat.mirror_activity as mirror_activity
import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_background as mirror_background
import tower_app.features.web.home.mirror_embed as mirror_embed
import tower_app.features.web.chat.mirror_branch as mirror_branch
import tower_app.features.web.chat.mirror_chat_view as mirror_chat_view
import tower_app.features.web.chat.mirror_ctx as mirror_ctx
import tower_app.features.sessions.launch.mirror_ui_new_session as new_session
import tower_app.features.web.chat.mirror_feed_delta as delta
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.web.home.mirror_category as mirror_category
import tower_app.features.sessions.runtimes.mirror_codex as mirror_codex
import tower_app.features.web.chat.mirror_parent as mirror_parent
import tower_app.features.web.chat.mirror_send as mirror_send
from tower_app.features.web.chat.mirror_ui_ctl import LIST_MAIN, LIST_SW
import tower_app.features.web.chat.mirror_status_fill as mirror_status_fill
import tower_app.features.web.core.mirror_approve as appr
import tower_app.features.web.chat.mirror_img as mirror_img
import tower_app.features.web.home.mirror_list as mirror_list
import tower_app.features.web.home.line_status as line_status
import tower_app.features.web.home.mirror_session_seen as session_seen
import tower_app.features.web.chat.mirror_ui_waitlist as waitlist_ui
import tower_app.features.sessions.launch.mirror_macbtn as mirror_macbtn
import tower_app.features.web.chat.mirror_model_pending as pending
import tower_app.features.web.chat.mirror_msgcache as mc
import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_plugins as plugins
import tower_app.features.web.chat.mirror_panel as mirror_panel
import tower_app.features.web.chat.mirror_artifacts as mirror_artifacts
import tower_app.features.web.chat.mirror_crons as mirror_crons
import tower_app.features.web.home.mirror_pins as mirror_pins
import tower_app.features.web.core.mirror_settings as mirror_settings
import tower_app.features.web.chat.mirror_subagents as mirror_subagents
import tower_app.features.web.chat.mirror_tools as mirror_tools
import tower_app.features.web.chat.mirror_tools_html as mirror_tools_html
import tower_app.features.web.home.mirror_summary as mirror_summary
import tower_app.features.web.core.mirror_wait as mirror_wait
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.sessions.herdr_cli as pb
from tower_app.features.web.home.mirror_links import _line, chat_url  # noqa: F401（chat_url 给 mirror_server 用）
import tower_app.features.web.core.mirror_title_css as title_ui  # 标题区布局样式（.swwrap），改名入口已下线
from tower_app.features.web.core.mirror_mask import display, raw_key  # noqa: F401（raw_key 给 mirror_server 用）
from tower_app.features.web.core.mirror_transcript import NOTICES, _tail_lines, route_last, route_messages, transcript_path
from tower_app.features.web.chat.mirror_transcript_parse import _parse
from tower_app.features.web.chat.mirror_bubbles import _stamp, _bubble, _bubbles
import tower_app.features.web.chat.mirror_ui_model as ui_model
import tower_app.features.web.chat.mirror_ui_railsize as ui_railsize
import tower_app.features.web.core.mirror_ui_viewer as ui_viewer
from tower_app.features.web.chat import mirror_sessions_ui as sessions_ui
from tower_app.features.web.chat.mirror_sessions_ui import CSS, JS

TAIL = 2 * 1024 * 1024
TAIL_MAX = 16 * 1024 * 1024  # 截图等大块记录多时尾部 2MB 装不下几条，不够就往前多读，最多到这
INITIAL_MSGS = 30  # 首屏与切会话默认只加载最近 30 条气泡；上滚翻页仍每次 80 条，完整历史全部保留
DOT = {"working": ("#1f9d55", "在跑"), "done": ("#2f6fdb", "做完"), "blocked": ("#e5484d", "等确认")}
IDLE = ("#8b8d98", "空闲")
_SESSION_CACHE, _SESSION_LOCK = None, threading.Lock()  # 锁只护缓存读写，绝不包住发现本身
_DISCOVER_LOCK = threading.Lock()  # 要新快照的请求排在这里，只有一个真去发现；读旧快照的不经过它
_SESSION_REFRESHING = False


def _refresh_sessions_bg():
    """后台静默刷新 _SESSION_CACHE：让切会话请求直接读最新内存快照，不再撞上 2 秒过期锁。"""
    global _SESSION_CACHE, _SESSION_REFRESHING
    started = time.monotonic()
    mine = _DISCOVER_LOCK.acquire(blocking=False)
    try:
        if not mine:  # 已有请求在发现，它会写回缓存，不并行再跑一轮
            return
        groups = _sessions()
        if groups is not None:
            with _SESSION_LOCK:
                if _SESSION_CACHE is None or _SESSION_CACHE[0] < started:
                    _SESSION_CACHE = time.monotonic(), groups
    except Exception:
        fail_log.note()
    finally:
        if mine:
            _DISCOVER_LOCK.release()
        with _SESSION_LOCK:
            _SESSION_REFRESHING = False


def _discover(force):
    """重新发现并写回缓存 -> groups。同时只有一个线程在发现；排队等到时别人刚发现过就直接用（force 除外）。"""
    global _SESSION_CACHE
    with _DISCOVER_LOCK:
        if not force:
            with _SESSION_LOCK:
                hit = _SESSION_CACHE
            if hit is not None and time.monotonic() - hit[0] < 2:
                return hit[1]
        groups = _sessions()
        with _SESSION_LOCK:
            _SESSION_CACHE = time.monotonic(), groups
        return groups


def sessions(force=False, stale_ok=False):
    """共享 2 秒发现快照；每个请求拿独立可变副本供 enrich/feed 修改。

    force=True 绕开缓存、立刻重新发现：切换执行前复核身份和忙闲必须看实时快照，2 秒窗口里换人/开跑都算「已变」。
    stale_ok=True（切会话首包热路径）：已有缓存但超 2 秒时直接回当前快照并在后台静默刷新，不阻塞点击。"""
    global _SESSION_REFRESHING
    start_bg = False
    with _SESSION_LOCK:
        hit = _SESSION_CACHE
        expired = hit is None or time.monotonic() - hit[0] >= 2
        stale = stale_ok and not force and hit is not None and hit[1] is not None
        if stale and expired and not _SESSION_REFRESHING:
            _SESSION_REFRESHING = start_bg = True
    if start_bg:
        try:
            threading.Thread(target=_refresh_sessions_bg, daemon=True, name="mirror-sessions-refresh").start()
        except RuntimeError:
            with _SESSION_LOCK:
                _SESSION_REFRESHING = False
    out = copy.deepcopy(_discover(force) if not stale and (force or expired) else hit[1])  # 缓存里那份写入后不再改，锁外拷
    _overlay_titles(out)  # 缓存里存 herdr 原名；台账标题只叠在每请求的副本上
    return out


def identities():
    """现查每个窗口是谁（会话号、名字、状态、所在标签页），不带归属和后台任务；给登记父子、发消息这类新开进程的用。"""
    from tower_app.features.web.home.mirror_session_discovery import identities as find
    groups = find(sys.modules[__name__])
    _overlay_titles(groups)
    return groups


def _sessions():
    """发现 CLI/desktop 与未就绪 pane，复用同一快照。"""
    from tower_app.features.web.home.mirror_session_discovery import build
    return build(sys.modules[__name__])


def messages(path, limit=INITIAL_MSGS):
    """-> [(role 'me'|'ai'|'peer', 名字, 文字, 时间戳)] 最近 limit 条；读不到返回 None。"""
    out = _messages(path, limit)
    return None if out is None else [m[:4] for m in out if m[0] not in ("tools", "done", "ans", "bg", "compact", "think")]


def _messages(path, limit=INITIAL_MSGS, side=False):
    if not path:  # 会话还没落盘 transcript：按「读不到」处理，由调用方决定怎么回
        return None
    if own := ai.owner(path):
        return ai.call(own, "messages", path, limit)
    return route_messages(path, limit, side, lambda: mc.get(path, (limit, side, TAIL, TAIL_MAX, mirror_branch.REVISION), lambda: _messages_raw(path, limit, side)))  # 源和回退证据没变就复用


def _messages_raw(path, limit=80, side=False):
    """同 messages，每条末尾多一项 imgs=[(media_type, base64)]；工具组条目是 ("tools", [工具], 首个工具 id, 时间戳, [])。
    返回值带 .ov（任务清单、文件改动汇总）。先读末尾 TAIL，不够 limit 条就翻倍往前读，到链头/文件头或 TAIL_MAX 为止。"""
    tail = TAIL
    while True:
        try:
            lines, whole = _tail_lines(path, tail)
        except OSError:
            return None
        out = _parse(lines, side, whole)
        if len(out) >= limit or whole or tail >= TAIL_MAX:
            return mirror_tools.Ms(out[-limit:], out.ov)
        tail *= 2


def _msgs(pane):
    path = transcript_path(pane)
    ms = _messages(path) if path else None
    return path, (None if ms is None else _bubbles(ms, pane)), (ms.ov if ms is not None else None)


def _last(path):
    return _last_info(path)[0]


def _last_info(path):
    """返回摘要文字和最新对话时间；专用来源沿用原时间口径。"""
    if ai.owner(path):
        out = _messages(path) or []
        return next((m[2] or "[图片]" for m in reversed(out) if m[0] in ("me", "ai", "peer")), ""), None
    if (got := route_last(path, lambda: None)) is not None:
        return got, None
    try:
        out = _parse(_tail_lines(path, 128 * 1024)[0], tools=False)
    except OSError:
        return "", 0
    out = [m for m in out if m[0] not in ("agent", "tools", "done", "ans", "bg", "compact", "think")
           and not (m[0] == "ai" and str(m[2]).startswith(NOTICES))]  # 摘要只看真消息
    return (out[-1][2] or "[图片]") if out else "", mirror_summary.message_time(out)


def _overlay_titles(groups):
    """台账改了标题 -> 会话显示名跟着改（首页看板、左栏、会话页头取同一份）。

    只替换任务线 `#编号` 后面那段文字，前缀和 `raw_name` 都留着：排序（按编号）、搜索、
    常驻会话按名字找 pane 的判定全不受影响。常驻会话名不带 `#编号`，一律不动。"""
    if not groups:
        return
    from tower_app.features.web.core import mirror_plugins, session_meta
    titles = mirror_plugins.ask("hub.title_map", default={}, safe=True) or {}
    for _, panes in groups:
        for pane in panes:
            pane["raw_name"] = pane.get("raw_name") or pane["name"]
            row = titles.get(pane["id"])
            if not row:
                saved = session_meta.name_of(pane["id"], pane.get("sid") or "")
                if saved:
                    pane["name"] = saved
                continue
            pane.update(title_id=row["id"], title_pane=row["pane"], title_created=row["created"])
            text = (row["title"] or "").strip()
            # 名字里的编号以台账为准（pane 标签可能还挂着旧号的字母后缀）；台账没编号就只在原名前补
            if text:
                prefix = f"#{row['id']}" if str(row["id"]) else ""
                pane["name"] = f"{prefix} {text}" if prefix else text


def _enrich(groups):
    """列表要的摘要、时间。"""
    mirror_summary.enrich(groups, transcript_path, _last_info, timed=True)
    for _, panes in groups:
        for pane in panes:
            if ai.can(pane, "source") and not ai.apart(pane):
                if path := ai.call(pane, "source", pane):
                    pane["sum"] = mirror_summary.digest(_last(path))
                    updated = pane.get("updated_at")
                    if type(updated) in (int, float) and 0 < updated <= time.time() + 60:
                        pane["mt"], pane["ago"] = updated, mirror_summary.ago(updated)


def _activity(pane, path):
    """会话在跑时 -> {"k","v"}（正在做什么），否则 None。"""
    if ai.owner(path) or pane["status"] != "在跑" or not path:
        return None
    try:
        return mirror_activity.last_step(_tail_lines(path, 256 * 1024)[0])
    except OSError:
        return None


def _older(path, pane, before, page=80, side=False, base=None):
    import tower_app.features.web.chat.mirror_history as mirror_history
    return mirror_history.page(path, pane, before, True, page, side, base)


def image(pane, msg_id, n):
    """pane dict + 消息 id + 序号 -> (状态码, media_type, 字节)。"""
    if hit := mirror_img.recall(mirror_img.url(pane["id"]), pane.get("sid"), msg_id, n):
        return hit
    path = transcript_path(pane)
    if ai.owner(path):
        return 404, "", b""
    result = mirror_img.pick((_messages(path, 600) if path else None) or [], msg_id, n)
    if result[0] != 404 or not path or ai.can(pane, "chain"):
        return result
    import tower_app.features.web.chat.mirror_source as mirror_source
    try:
        _, idx = mirror_source.index(path)
        offset = idx["images"].get(msg_id)
        return mirror_img.pick(_parse([mirror_source.read(path, offset)], tools=False), msg_id, n) if offset is not None else result
    except (OSError, ValueError):
        return 404, "", b""


def _subs(pane, path): return mirror_subagents.subs(pane, path)


def _git(pane, path, groups=None):
    """Git 徽标：交给 git_changes 插件统一裁决与汇总；插件关闭时返回 None。"""
    rows = [p for _, ps in groups for p in ps] if groups else None
    return mirror_plugins.ask("git.session_badge", pane, path, rows, default=None, safe=True)


_GIT_LAST = {}  # (pane, 会话) -> 上一轮算好的 Git 摘要；切会话首包直接带上，不为它现算


def _git_keep(pane, val):
    key = (pane["id"], pane.get("sid"))
    _GIT_LAST.pop(key, None)
    _GIT_LAST[key] = val
    while len(_GIT_LAST) > 200:
        _GIT_LAST.pop(next(iter(_GIT_LAST)), None)
    return val


def _session_git(pane, path, ring):
    """页脚跟会话 cwd：复用本轮圆环数据，无用量时仍走插件缓存。"""
    if ring and "git" in ring:
        return ring["git"]
    return mirror_plugins.ask("git.session_info", pane, path, default=None, safe=True)


def warm(selected):
    pane = next((p for p in pb._list("pane", "list").get("panes", []) if p["pane_id"] == selected), None)
    if not pane or not (sid := (pane.get("agent_session") or {}).get("value")): return False
    path = transcript_path({"sid": sid, "agent": pane.get("agent")})
    if path: mirror_plugins.ask("git.warm", pane, path, default=None, safe=True)
    if ai.can(pane, "chain"): return False
    if path: _messages(path)
    return True


def feed(selected, before=None, *, part=None, embed=False, since=None, after=None, nonav=False, qindex=False, until=None, peek=False):
    """/s/<pane>/m 的 JSON 数据；pane 不存在返回 None。before=<msg-id> 时只回更早的一页；qindex=True 回全量提问目录；peek=True 是后台预取，不算看过。"""
    groups = sessions(stale_ok=True)  # 轮询/首包都读现成快照，过期在后台刷新；要实时的动作自己 force
    pane = next((p for _, ps in groups or [] for p in ps if p["id"] == selected), None)
    if not pane:
        return None
    if not pane.get("sid"):
        if qindex:
            return {"questions": []}
        import tower_app.features.sessions.launch.mirror_pending_session as mirror_pending_session
        data = mirror_pending_session.feed(sys.modules[__name__], pane, groups, part, embed, since, nonav=nonav)
        return dict(data, session_git=None)
    if qindex:
        import tower_app.features.web.chat.mirror_history as mirror_history
        return mirror_history.questions(transcript_path(pane), pane)
    if before or after:
        import tower_app.features.web.chat.mirror_history as mirror_history
        return mirror_history.page(transcript_path(pane), pane, before or after, before is not None, until=until)
    mc.warm(groups, selected, transcript_path, _messages)
    tok = "part" if part else mirror_wait.token(pane, mirror_wait.statuses(sessions))  # part 首包给哨兵 tok：前端立即异步拉首轮 /m 补外围件，不挂 20s 长轮询
    path, bs, ov = _msgs(pane)
    _enrich(groups)
    if not peek:
        session_seen.mark(pane["id"], pane.get("mt"))  # 打开就算看过了：未读只看没打开过的会话
        if pane.get("status") != "在跑":
            plugins.tell("session_viewed", {"pane_id": pane["id"]})  # 这一轮结果用户看过了
    act = _activity(pane, path)
    color, dot_label = mirror_list.indicator(pane)
    approval = (ai.call(pane, "desktop_approval", pane) if pane.get("source") == "desktop" else
                appr.card(pane) if not ai.foreign(pane) or ai.can(pane, "question") else None)
    line = _line(pane["id"])  # 台账线只读一次：资料面板和任务卡共用
    if part:
        # 切会话首包只同步出对话区：左栏/圆环/Git/插件资格留给紧随其后的首轮 /m 异步补齐，避免被 git/prio 拖成 3-7 秒
        st_line = mirror_status_fill.status_fast(pane, path)
        side_val, ring_val, git_val = None, None, _GIT_LAST.get((pane["id"], pane.get("sid")))
    else:
        st_line = mirror_status_fill.status(pane, path)
        side_val = mirror_list.side(groups, selected, mirror_pins.load())
        ring_val = mirror_ctx.card(pane, path)
        git_val = _git_keep(pane, _git(pane, path, groups))
    extra_feed = {}
    for _, got in plugins.ask_all("chat.feed", pane, part):
        if isinstance(got, dict):
            extra_feed.update(got)
    plan_val = plugins.ask("progress.card", pane.get("sid"), (ov or {}).get("todo"), act,
                           plugins.ask("progress.turn", path, default=None, safe=True),
                           default=None, safe=True)  # 清单一份给两处：对话流末尾那张卡 + 右栏任务卡
    rev = ai.call(ai.owner(path), "stamp", path, default="") if ai.owner(path) else ""
    data = {"identity_pending": False, **mirror_tools.summary(ov), "msgs": delta.messages(bs), "order": [bid for bid, _ in bs or []], "history_rev": rev, "status": pane["status"], "color": color, "dot_label": dot_label,
            **{key: pane.get(key, "" if key in ("send_reason", "send_mode") else False)
               for key in ("send_supported", "can_send", "can_stop", "can_attach", "send_reason", "send_mode")},
            "status_line": st_line, "model_pending": pending.tick(pane, lambda: sessions(force=True)), "reminders": mirror_plugins.ask("remind.snapshot", default={"items": [], "tok": "0"}, safe=True),
            "bgrun": mirror_background.state(pane), "bgfoot": mirror_background.footer(pane), "appr": approval, "can_approve": bool(approval and approval.get("opts")), "side": side_val, "panes": mirror_list.panes(groups), **_waitlist(groups, selected), "act": act, "subs": _subs(pane, path), "ring": ring_val, "git": git_val, "tok": tok,
            "plan": plan_val, "awdone": sorted(awaiting_done.marks(pane.get("sid"))),
            **_panel(pane, line, bs), "goals": plugins.ask("task.render", pane, line, plan_val, default="", safe=True), "crons": _crons(path),
            "codex": mirror_codex.render(pane), **extra_feed,
            "sessions": [{"id": p["id"], "color": p["color"], "status": p["status"], "hub": p.get("hub", "work")} for _, ps in groups for p in ps]}
    if not part:  # 首包不带这一项：前端先摆上次那行（mirror_ui_a 的 GITM），带个空值会把它抹掉
        data["session_git"] = _session_git(pane, path, data["ring"])
    data = delta.pack(selected, data, None if part else since)
    if part:
        sw = mirror_list.sw(pane, _sw_title(pane))
        nav = "" if embed or nonav else mirror_nav.head("/s", "/s")
        data.update(main=_chat(pane, part, data if bs is not None else {**data, "msgs": None}),
                    pid=pane["id"], sw=sw, nav=nav, bodyclass="emb" if embed else "",
                    tid=pane.get("title_id") or "")
    return data


def _crons(path):
    """本会话 AI 创建的生效定时任务；读失败兜底空列表，不拖垮会话页。"""
    try:
        return mirror_crons.collect(path)
    except Exception as e:
        sys.stderr.write(f"crons collect failed path={path}: {e!r}\n")
        return []


def _panel(pane, line, bs):
    """资料面板五件套 + 产物清单 arts；产物只读已算好的讲解页清单和气泡，归集失败只丢产物、不拖垮会话页。"""
    out = dict(zip(("mat", "matdot", "hasdoc", "docbody", "docs"), mirror_panel.render(pane, line, bubbles=bs)))
    try:
        out["arts"] = mirror_artifacts.collect(out["docs"], bs)
    except Exception as e:
        sys.stderr.write(f"artifacts collect failed pane={pane.get('id')}: {e!r}\n")
        out["arts"] = []
    return out


GUEST_SHELL = {"msgs": [], "history_rev": "", "matdot": False, "hasdoc": False, "docbody": None, "docs": [], "arts": [], "mat": "", "codex": "",
               "ring": None, "git": None, "bgrun": None, "subs": [], "plan": None, "goals": "", "crons": None, "status_line": None}


def _chat(pane, tok=None, data=None, guest=False):
    """guest=True：只出空壳（对话、右栏、资料面板都等首轮 /s/m 经访客净化后再填），首屏 HTML 里不带任何未脱敏的会话内容。"""
    if guest and data is None:
        data = dict(GUEST_SHELL)
    if data is None and not pane.get("sid"):
        import tower_app.features.sessions.launch.mirror_pending_session as mirror_pending_session
        data = mirror_pending_session.data(sys.modules[__name__], pane)
    if data is None:
        path, bs, ov = _msgs(pane)
        act = _activity(pane, path)
        line = _line(pane["id"])
        plan_val = plugins.ask("progress.card", pane.get("sid"), (ov or {}).get("todo"), act,
                               plugins.ask("progress.turn", path, default=None, safe=True),
                               default=None, safe=True)
        rev = ai.call(ai.owner(path), "stamp", path, default="") if ai.owner(path) else ""
        extra_feed = {}
        for _, got in plugins.ask_all("chat.feed", pane, False):
            if isinstance(got, dict):
                extra_feed.update(got)
        data = {"msgs": None if bs is None else delta.messages(bs), "history_rev": rev,
                "git": _git(pane, path),
                "plan": plan_val, "awdone": sorted(awaiting_done.marks(pane.get("sid"))),
                **_panel(pane, line, bs), "goals": plugins.ask("task.render", pane, line, plan_val, default="", safe=True), "crons": _crons(path),
                "ring": mirror_ctx.card(pane, path) if tok else None,
                "status_line": mirror_status_fill.status(pane, path),
                "bgrun": mirror_background.state(pane) if tok else None,
                "subs": _subs(pane, path), "codex": mirror_codex.render(pane), **extra_feed}
    return mirror_chat_view.render(pane, tok, data, guest=True) if guest else mirror_chat_view.render(pane, tok, data)


MAX_SAY = 4000
EMBED_CSS = (
    "html body.emb{margin:0}"
    "body.emb .bar,body.emb .side,body.emb .scrim,body.emb .rail,body.emb .main>.rrz,body.emb #fdl,body.emb #fdr,body.emb #gitbar{display:none!important}"
    "body.emb .main.railon{padding-right:0!important}"
    "body.emb .main.railon .sht{right:0!important}"
    "body.emb .main.railon .latest{left:50%!important}"
)  # 嵌入模式：藏导航条、左栏、右栏（Git/任务）与底栏 Git 条（DOM 还在，页面脚本照常找得到）


def send(pane_id, text, files=(), *, expected="", eligible=None):
    """只给当前列表选中的会话发文本；桌面走 daemon，其余保留 herdr 入口。"""
    text = (text or "").strip()
    if (not text and not files) or len(text) > MAX_SAY:
        return 400, f"消息为空或超过 {MAX_SAY} 字"
    def current(groups):
        return next((p for _, rows in groups or [] for p in rows if p["id"] == pane_id), None)

    def matches(row):
        from tower_app.features.web.chat.mirror_send_receipts import identity
        return row is not None and identity(row) == expected and (eligible is None or eligible(row))

    pane = current(sessions(force=True) if expected else sessions())
    if expected and not matches(pane):
        return 409, "会话身份已变化，未投递"
    if not pane:
        return 404, "找不到这个会话"
    if why := ai.no_send(pane):
        return 403, why
    if not pane.get("sid"):
        return 409, ai.no_sid(pane)
    if pane.get("source") == "desktop":
        return ai.call(pane, "desktop_send", pane, text, files, default=(403, "这个桌面会话暂不支持发送"))
    if files:
        return 400, "此发送入口不接收附件参数"
    if text.startswith("!"):
        return 400, "! 开头的消息终端会当 shell 命令执行，网页不转发；去掉 ! 再发，或到 Mac 上输入"
    if pane.get("readonly"):
        return 403, "桌面会话只读，请在原应用中操作"
    if expected:
        def still_current():
            row = current(sessions(force=True))
            return matches(row) and not row.get("readonly") and row.get("source") != "desktop"
        return mirror_send.send(pane, text, still_current=still_current)
    return mirror_send.send(pane, text)


def _waitlist(groups, selected=""):
    rows = line_status.waitlist(groups)
    return waitlist_ui.data(rows, selected)


def _running(groups):
    """在跑条数（Mac 菜单栏的数字）：只数各条线的组长，执行者不重复算。"""
    return sum(1 for _, ps in groups or [] for p in ps
               if p.get("line_root") == p["id"] and p.get("line") == "run")


_WL_CACHE, _WL_LOCK, WL_TTL = None, threading.Lock(), 4.0  # 结果级缓存：多标签页 10 秒一轮，4 秒内只算一次


def waitlist_data():
    """GET /waitlist/m：非会话页的待你指示圆钮只要这几个字段，不生成整页 feed（同一份 sessions/enrich/_waitlist 链）。
    结果缓存约 4 秒，带锁：多标签页并发进来只有第一个真算，其余等它算完拿同一份。"""
    global _WL_CACHE
    with _WL_LOCK:
        if _WL_CACHE is None or time.monotonic() - _WL_CACHE[0] >= WL_TTL:
            groups = sessions(stale_ok=True) or []
            _enrich(groups)
            wl_data = _waitlist(groups)
            wl_data.pop("wrec", None)  # 聊天页顶部单行入口只在会话页用，别的页面不下发（字段与老前端保持一致）
            _WL_CACHE = time.monotonic(), {**wl_data, "running": _running(groups)}  # 算失败不进缓存，下次照常重试
        return copy.deepcopy(_WL_CACHE[1])  # 深拷贝：items 是嵌套列表，调用方改了不能污染缓存


def side_html(selected=None):
    """左栏列表 HTML（置顶/取消置顶后整段回给页面）。"""
    groups = sessions() or []
    _enrich(groups)
    return mirror_list.side(groups, selected, mirror_pins.load())


def side_token():
    """左栏版本号：会话状态、台账、置顶变了就变；30 秒桶让「在跑」超时变「已停」也能刷出来。"""
    return hashlib.sha1(f"{mirror_wait.statuses(sessions)}|{int(time.time() // 30)}".encode()).hexdigest()[:16]


def side_feed():
    """GET /side/m：停在列表页（没选会话）时只要左栏。herdr 不可用返回 None，页面留着上次的列表。"""
    tok, groups = side_token(), sessions(stale_ok=True)  # 先取版本号再渲染：渲染途中又变的，下一轮立刻补上
    if groups is None:
        return None
    _enrich(groups)
    return {"tok": tok, "side": mirror_list.side(groups, None, mirror_pins.load())}


def _sw_title(pane):
    """会话页左上角标题：台账标题已在 `_overlay_titles` 叠进 pane 名，这里只做展示，不带改名入口。"""
    return f'<span class="nm">{html.escape(pane["name"])}</span>'


def page(selected=None, tok=None, embed=False, guest=False):
    """guest=True（访客单会话只读壳）：同一份原生会话页，但不下发左栏会话列表/全局导航/新建会话/设置弹层/终端钮，tok 是访客 CSRF 而非主站令牌。
    embed=True（/s/<pane>?embed=1，嵌在管家、运营等页面里的 iframe）：只留对话区和输入框，不带导航、左栏、设置入口。"""
    groups = sessions(stale_ok=True)
    pane = next((p for _, ps in groups or [] for p in ps if p["id"] == selected), None)
    sw = LIST_SW
    panes_attr = ""  # 只有完整拿到列表才给原生端上报；embed 没有左栏，同样不给
    if groups is None:
        side, wl, main = "", {}, '<div class="hint">（herdr 不可用）</div>'
    else:
        _enrich(groups)
        mc.warm(groups, selected, transcript_path, _messages)
        side, main = ("" if embed or guest else mirror_list.side(groups, selected, mirror_pins.load())), (_chat(pane, tok, guest=guest) if pane else LIST_MAIN)
        if not embed and not guest:
            panes_attr = " data-panes='" + html.escape(json.dumps(mirror_list.panes(groups)), quote=True) + "'"
        if pane:
            sw = mirror_list.sw(pane, _sw_title(pane))
    inject = (lambda doc: doc.replace("</head>", ui_viewer.HEAD + "</head>", 1)) if guest else mirror_settings.inject  # 访客页只带看大图，不带设置/番茄钟/皮肤等主人端注入
    return inject('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
            f'<title>会话</title>{"<style>" if guest else "<style id=\"mirror-page-css\">"}{sessions_ui.page_css(guest)}{"" if guest else "</style><style>"}{EMBED_CSS + title_ui.CSS if embed else title_ui.CSS if guest else new_session.CSS + title_ui.CSS}</style>{"" if embed or guest or not pane else ui_railsize.HEAD}</head><body{" class=\"emb\"" if embed else "" if pane else " class=\"home tn-pad\""} data-csrf="{html.escape(tok or "")}"{"" if embed or guest else " data-list"}>'
            f'<header class="bar">{"" if embed or guest else mirror_nav.head("/s", "/s" if pane else None)}'
            f'<b class="ttl">会话</b><span class="swwrap"><button type="button" class="sw" id="sw" aria-label="切换会话">{sw}</button></span></header>'
            f'{"" if embed or guest else plugins.ask("forecast.html", default="", safe=True)}'
            f'<div class="wrap"><div class="side" data-tok="{html.escape(tok or "")}">'
            f'{"" if embed or guest else new_session.side_button()}<div id="sidelist"{panes_attr}>{side}</div></div><div class="main" id="main" data-pid="{html.escape(pane["id"] if pane else "")}">{main}</div></div>'
            '<div class="scrim" id="scrim"></div>'
            f'{ui_model.fill(sessions_ui.page_js(guest))}{mirror_embed.js() if embed else ""}{"" if guest else mirror_macbtn.JS}'
            f'{"" if embed or guest else new_session.HTML + new_session.JS}</body></html>')
