"""mirror_summary.py — 会话列表每项的「最近一条消息摘要 + 相对时间」。按 transcript 的 (路径, mtime, 大小) 缓存，
文件没变不重读；本地列表摘要按原文（display），别的用途用 masked_digest。find(pane)->路径，last(路径)->最近一条消息文字，由 mirror_sessions 传入。"""
import os, re, time
from datetime import datetime

import tower_app.features.sessions.ai as ai
from tower_app.features.web.core.mirror_mask import display, mask
from tower_app.features.notify.reminders.mirror_stuck import stuck

N = 40
_cache = {}
BOLD = re.compile(r"(?<![A-Za-z0-9_/*])\*\*(?=[^\s*/])((?:(?!\*\*).)+)(?<=[^\s*])\*\*(?!\*)")
OPEN = re.compile(r"^([-\s]*)\*\*(?=[^\s*/])|(?<![A-Za-z0-9_/*])\*\*(?=[^\sA-Za-z_*/.])")   # 一行截断后只剩前一半的；句中的 **kwargs、**.md 不是


def ago(ts, now=None):
    d = max(0, (now or time.time()) - ts)
    if d < 60:
        return "刚刚"
    for sec, unit in ((86400, "天"), (3600, "小时"), (60, "分钟")):
        if d >= sec:
            return f"{int(d // sec)} {unit}前"


def clean(text):
    """一行预览里的加粗星号、反引号只是排版标记，去掉；三个以上的连星是遮码，乘方和 `**/` 路径不是加粗，都留着。"""
    return OPEN.sub(lambda m: m.group(1) or "", BOLD.sub(r"\1", text or "")).replace("`", "")


def _digest(text, conv):
    t = clean(" ".join(conv(text or "").split()))  # 压平后、截断前去记号：加粗可能跨行，截完又只剩前一半
    return t[:N] + "…" if len(t) > N else t


def digest(text):
    """本地会话列表摘要：原文，不遮。"""
    return _digest(text, display)


def masked_digest(text):
    """非展示（外发/诊断）摘要：保持脱敏。"""
    return _digest(text, mask)


def cache_key(kind, text, raw=True):
    """缓存键带上口径与内容，展示摘要与脱敏摘要互不复用。"""
    import hashlib
    mode = "raw" if raw else "masked"
    return kind + ":" + mode + ":" + hashlib.sha1(text.encode("utf-8", "surrogateescape")).hexdigest()


def message_time(messages):
    latest = 0
    for message in messages:
        try:
            stamp = datetime.fromisoformat(message[3].replace('Z', '+00:00')).timestamp()
        except (AttributeError, ValueError, OverflowError, OSError):
            continue
        latest = max(latest, stamp)
    return latest


def enrich(groups, find, last, *, timed=False):
    """给 groups 里每个 pane dict 补 sum（摘要）、ago（相对时间）、mt（transcript 修改时间戳）和 stuck（卡在 API Error 时的错误原文，没卡住为空串）；读不到 transcript 的为空。"""
    for _, ps in groups:
        for p in ps:
            p["sum"] = p["ago"] = p["stuck"] = ""
            p["mt"] = None
            p.pop("message_mt", None)
            if ai.apart(p):
                continue
            path = find(p)
            try:
                st = os.stat(path) if path else None
            except OSError:
                st = None
            if not st:
                continue
            key = (path, st.st_mtime_ns, st.st_size)
            slot = (p["id"], timed)
            hit = _cache.get(slot)
            if not hit or hit[0] != key:
                result = last(path)
                text, stamp = result if timed else (result, None)
                if stamp is not None:
                    if hit and hit[0][0] == path and hit[0][2] < st.st_size:
                        stamp = max(stamp, hit[3] or 0)
                    stamp = min(stamp, st.st_mtime)
                hit = _cache[slot] = (key, digest(text), display(stuck(path)), stamp)
            p["sum"], p["ago"], p["mt"], p["stuck"] = hit[1], ago(st.st_mtime), st.st_mtime, hit[2]
            if hit[3] is not None and p.get('agent') == 'claude':
                p['message_mt'] = hit[3]
