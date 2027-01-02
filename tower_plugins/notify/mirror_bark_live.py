"""推送前后看一眼会话记录：它是不是又跑起来了、确认框还在不在、用户最后什么时候开的口。
看板拿到的会话状态会慢几秒，只凭状态推就会出现「明明还在跑却通知」。
prune() 每轮把过期的通知撤出列表（会话接着跑了、确认框没了、窗口关掉了）；已弹出的系统横幅撤不回来。"""
import json
import re
from datetime import datetime

import tower_app.features.sessions.herdr_cli as pb
import tower_plugins.notify.mirror_bark_event as ev
import tower_plugins.notify.mirror_notify_inbox as inbox
import tower_app.features.web.core.mirror_transcript as tr
import tower_app.features.web.home.line_bg as line_bg
from tower_app.features.web.core.mirror_session_id import PANE_RE

RUNNING = "在跑"
LONG = 3600   # 秒：正常的全量测试排队也常超过半小时；后台任务跑过这么久，之后的回复不再等它（多半是一直挂着的服务）
GHOST, GAP = 5, 30   # 秒：找不到待批的调用时，连着看到这么久才信；隔了 GAP 没再看到就重新算
_ASKED, _OPEN = {}, {}   # pane id -> ((path, mtime_ns, size), 结果)
_ghosts = {}   # pane id -> (第一次看到, 最近一次看到)
pulled = set()   # 因为会话自己接着跑而撤掉、用户还没看过的 pane


def _entries(path):
    for raw in reversed(tr._tail_lines(path)[0]):
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        if isinstance(o, dict) and (entry := tr._entry(o)):
            yield entry


def _by_user(entry):
    return entry[0] == "user" and any((tr._classify("user", text) or [""])[0] == "me" for text in tr._texts("user", entry[1]))


def _last_asked(path):
    return next((str(entry[2] or "") for entry in _entries(path) if _by_user(entry)), "")


def _open_call(path):
    """这一轮里还有没拿到结果的工具调用。"""
    done = set()
    for entry in _entries(path):
        blocks = [b for b in entry[1] if isinstance(b, dict)] if isinstance(entry[1], list) else []
        done.update(b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result")
        if any(b.get("type") == "tool_use" and b.get("id") not in done for b in blocks):
            return True
        if _by_user(entry):
            return False
    return False


def asked_at(pane):
    """用户最后一次说话的时间；没说过给 ""，读不到会话记录给 None。别的会话发来的、后台任务通知、斜杠命令都不算。"""
    return ev.cached(_ASKED, pane, _last_asked)


def busy(pane):
    """记录末尾是新来的话或工具调用：新的一轮已经开始，或卡在半路。"""
    return bool(ev.replied_at(pane)) and ev.turn(pane) is None


def unfinished(started, replied, text):
    """活还没干完 -> 从什么时候开始等的，干完了给 None。started：最近一个还在跑的后台任务的启动时间；replied：最后回复时间，读不到给 0。"""
    if started is not None and replied - started < LONG:
        return started
    return replied or None if ev.still(text) else None


def background(pane):
    """单个会话：最近一个还在跑的后台任务的启动时间，没有给 None。"""
    return line_bg.pending(pane).get("last")


def ghost(pane, now):
    """状态说在等确认，记录里却没有待批的调用、或屏幕上已经没有框：多半是框刚没了、状态还没刷新，先不推；下一轮还这样就信它。"""
    if pane.get("agent") != "claude" or ev.cached(_OPEN, pane, _open_call) is not False and ev.prompt(pane):
        _ghosts.pop(pane["id"], None)
        return False
    first, last = _ghosts.get(pane["id"], (now, now))
    first = now if now - last > GAP else first
    _ghosts[pane["id"]] = first, now
    return now - first < GHOST


def _expired(item, pane):
    status = pane.get("status")
    if item["kind"] == "approval":
        return status == RUNNING or status != ev.APPROVAL and not ev.cached(_OPEN, pane, _open_call)
    if status != RUNNING:
        return False
    if busy(pane):
        return True
    try:   # 压缩上下文时也显示在跑，但没有新回复，不算
        return datetime.fromisoformat(ev.replied_at(pane)).timestamp() > item["ts"]
    except (TypeError, ValueError):
        return False


def _closed(ids):
    """窗口确实已经关掉的。Agent 重启、会话列表没读全时也会一时看不到，所以直接问 herdr；问不到就当没关。"""
    ids = {pid for pid in ids if re.fullmatch(PANE_RE, pid)}   # Codex 桌面版会话本来就没有窗口
    if not ids:
        return ids
    try:
        listed = {pane["pane_id"] for pane in json.loads(pb._herdr("pane", "list"))["result"]["panes"]}
    except (TypeError, ValueError, KeyError):
        return set()
    return ids - listed if listed else set()


def prune(panes):
    items = inbox.items()
    closed = _closed({item["pane"] for item in items} - set(panes))
    for item in items:
        if item["pane"] in closed:
            inbox.dismiss(item["id"])
            pulled.discard(item["pane"])
            print(f"[mirror] 窗口已关，撤掉通知 {item['pane']}", flush=True)
            continue
        pane = panes.get(item["pane"])
        if pane and _expired(item, pane):
            inbox.dismiss(item["id"])
            pulled.add(item["pane"])
