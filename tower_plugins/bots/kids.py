"""总管右栏「手下的会话」每行要的数据：归哪一组、一句话、任务几分之几。只看进度，答题在总管输入框上方（hub_answer）。"""
import os
import re
import time

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.sessions.session_key import identity
from tower_app.features.web.core import fail_log, mirror_plugins as plugins, mirror_transcript as mt
from tower_app.features.web.core.mirror_mask import mask
from tower_app.features.web.home.mirror_summary import clean

QUIET_MIN = 30  # 在跑却这么多分钟没写过一个字，算卡住
TAILS = 128 * 1024, 2 * 1024 * 1024  # 找最近一句先读记录末尾这么多；末尾全是工具输出、没找到话，再往前多读一次
_ASK = re.compile(r"^(?:你拍板?|你做|用户|你)\s*[：:]?\s*")
_OPTIONS = re.compile(r"^(.+?)\s*(?:：|:(?!//|\d)).*(?:[/／]|[（(](?:建议|推荐)[）)])")
_LEAD = re.compile(r"^(?:[-*+>#]+\s+|\d+[.．]\s+|\d+、\s*)+")  # 「3.5 秒」的 3. 不是列表号
_AWAITING = re.compile(r"(?m)^[\s*>#-]*AWAITING\s*[:：]")  # 单独起行的才是清单，句中提到的不算
_CODE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})(?![^\n]*`)[^\n]*$.*?(?:^[ \t]*\1[`~]*[ \t\r]*$|\Z)")  # 同一行就收尾的是行内代码，不是代码块
_said = {}


def topic(raw):
    """「你拍 首页：第一版（建议）/第二版」只留「首页」：选项点进去看；要他做的事整句留着。"""
    text = _ASK.sub("", raw)
    hit = _OPTIONS.match(text) if raw.startswith("你拍") else None
    return hit[1] if hit else text


def brief(text):
    """一条回复 -> 它的结论一句话：「在等你」往后不要，代码块、表格、转抄的答复也不要；只有标题时才用标题。"""
    title = ""
    for raw in _CODE.sub("", _AWAITING.split(text or "", maxsplit=1)[0]).splitlines():
        raw = raw.strip()
        row = _LEAD.sub("", clean(raw)).strip()
        if not row or "〔等你〕" in row or raw.startswith(("|", "---", "***")):
            continue
        if not raw.startswith("#"):
            return mask(re.split(r"(?<=[。！？])", row)[0].rstrip("。"))[:80]
        title = title or mask(row)[:80]
    return title


def _rows(path):
    """从新到旧读它的记录：一批不够再读更长的一批。专用来源（不是普通文件）自己会缓存。"""
    if ai.owner(path):
        yield sess.messages(path) or []
        return
    for size in TAILS:
        lines, whole = sess._tail_lines(path, size)
        yield sess._parse(lines, tools=False)
        if whole:
            return


def said(pane):
    """它自己最近说的一句；别人发给它的话不算。记录文件没变就用上次的。"""
    try:
        path = sess.transcript_path(pane)
        if not path:
            return ""
        try:
            stat = os.stat(path)
            key = str(path), stat.st_mtime_ns, stat.st_size
        except OSError:
            key = None  # 有的工具的记录不是普通文件：每次现读
        hit = _said.get(pane["id"])
        if key and hit and hit[0] == key:
            return hit[1]
        text = next((t for rows in _rows(path) for m in reversed(rows) if m[0] == "ai" and not str(m[2]).startswith(mt.NOTICES) and (t := brief(m[2]))), "")
        if key:
            _said[pane["id"]] = key, text
        return text
    except Exception:  # 一条会话读不出来，不能让整块面板空掉
        fail_log.note()
        return ""


def _stuck(pane, item, now):
    """卡在哪：接口报错停住了，或者在跑却很久没动静；没卡住给空串。"""
    if item.get("stuck"):
        return "接口报错，停住了"
    mins = (now - item["mt"]) / 60 if item.get("mt") else 0
    if pane.get("status") == "在跑" and mins >= QUIET_MIN:
        return f"{int(mins)} 分钟没动静" if mins < 60 else f"{int(mins // 60)} 小时没动静"
    return ""


def _plan(pane):
    """-> (正在做的那件, 「做完/总数」)；没写任务的都是空串。属于哪条线让任务插件自己认：这里逐个会话去查台账太慢。"""
    goals = (plugins.ask("task.read", pane, None, default=None, safe=True) or {}).get("goals") or []
    doing = next((g["title"] for g in goals if g.get("doing") and not g.get("done_at")), "")
    return mask(doing), f"{sum(bool(g.get('done_at')) for g in goals)}/{len(goals)}" if goals else ""


def _asking(asks, box):
    """等你的那行小字：几件、头一件是什么。"""
    if asks:
        first = clean(asks[0])
        return (f"{len(asks)} 件 · " if len(asks) > 1 else "") + mask(("要你做：" if first.startswith("你做") else "") + topic(first))
    return {"own": "弹了选择框，要进会话里点", "kid": "它派的会话弹了选择框"}.get(box, "有事等你")


def extra(pane, item, now=None):
    """一行的补充数据。group：ask 等你 / stuck 卡住 / run 在跑 / done 停着没事 / sleep 休眠；note 是那行小字。key 供「催一下」核对没换会话。"""
    now = now or time.time()
    out = {"group": "sleep", "note": "", "plan": "", "mins": 0, "key": ""}
    if pane.get("sleeping"):
        return out
    out["key"] = identity(pane) if pane.get("sid") else ""
    running = pane.get("status") == "在跑"
    box = "own" if pane.get("status") == "等确认" else "kid" if item.get("state") == "blocked" else ""
    stuck = "" if box else _stuck(pane, item, now)
    asks = []
    if not running and not stuck and box != "own":
        got = plugins.ask("hub.questions", pane, default=None, safe=True)  # 没开答题插件给 None，退回会话状态里记的
        asks = [a["text"] for a in got.get("asks") or []] if got is not None else [a["raw"] for a in item.get("mine") or []]
    out["group"] = "ask" if box or asks else "stuck" if stuck else "run" if running or item.get("state") == "working" else "done"
    if out["group"] == "ask":
        out["note"] = _asking(asks, box)
    elif out["group"] == "stuck":
        out["note"] = stuck
    else:
        doing, out["plan"] = _plan(pane) if out["group"] == "run" else ("", "")
        out["note"] = doing or said(pane)
    since = item.get("wait") if out["group"] == "ask" and item.get("wait") is not None else (now - item["mt"]) / 60 if item.get("mt") else 0
    out["mins"] = max(0, int(since))
    return out
