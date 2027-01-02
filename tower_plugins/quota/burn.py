"""burn.py — 按用量推算「这家工具本周额度几点用完」，并挑一个够用的工具（纯计算，不读写文件）。

速度 = 过去 24 小时的消耗；读数没攒满 24 小时，缺的那段按本周平均补，免得夜里没人用就误判成不耗。
"""
from datetime import datetime, timedelta

HOUR = 3600
WEEK = 7 * 24 * HOUR
SOON = 24 * HOUR     # 一天内会用完才提示
NEAR = 2 * HOUR      # 用完后两小时内就重置的，不值得换
MIN_AGE = 6 * HOUR   # 本周刚开始，平均速度还不可信
GONE = 99.5
ROOM = 15            # 对方至少还剩这么多才值得换过去
FIVE_FULL = 85       # 5 小时额度快满的，换过去也用不了


def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def same_cycle(a, b):
    """两次读到的重置时间会差几分钟，差一小时以内算同一周期。"""
    return _num(a) and _num(b) and abs(a - b) < HOUR


def add(points, at, used):
    """记一次读数，只留 24 小时内的；读数变小（换号、面板校正）就从头攒。"""
    kept = [p for p in points if at - 25 * HOUR <= p[0] < at]
    if kept and used < kept[-1][1] - 0.5:
        kept = []
    return kept + [[at, used]]


def forecast(used, reset, points, now):
    """-> {used, reset, time, empty, state}；算不出返回 None。state: gone 已用完 / soon 一天内用完 / ok 够用 / tight 重置前会用完但还早。"""
    if not (_num(used) and _num(reset)) or not now < reset <= now + WEEK * 1.05:
        return None
    age = max(0, now - (reset - WEEK))
    out = {"used": used, "reset": reset, "time": min(100, age / WEEK * 100), "empty": None}
    if used >= GONE:
        return {**out, "empty": now, "state": "gone"}
    if age < MIN_AGE:
        return {**out, "state": "ok"}
    average = used / age
    recent = [p for p in points if now - 24 * HOUR <= p[0] <= now]
    span = min(24 * HOUR, now - recent[0][0]) if recent else 0
    spent = max(0, used - recent[0][1]) if recent else 0
    rate = (spent + average * (24 * HOUR - span)) / (24 * HOUR)
    if rate <= 0:
        return {**out, "state": "ok"}
    out["empty"] = now + (100 - used) / rate
    if out["empty"] >= reset - NEAR:
        return {**out, "state": "ok"}
    return {**out, "state": "soon" if out["empty"] <= now + SOON else "tight"}


def usable(got, mine, five=None):
    """能不能建议换到它：撑得到重置、剩得比现在这家多且不止一点点、5 小时额度没快满。"""
    if not got or got["state"] != "ok" or 100 - got["used"] < max(ROOM, 100 - mine["used"]):
        return False
    return not (_num(five) and five >= FIVE_FULL)


def clock(at, now):
    """-> 「今晚 12 点」「明天早上 9 点」这种说法，四舍五入到整点。"""
    t = datetime.fromtimestamp(at + HOUR / 2).replace(minute=0, second=0, microsecond=0)
    if t.hour == 0:  # 0 点算前一天的夜里 12 点
        day, part, hour = (t - timedelta(days=1)).date(), "晚上", 12
    else:
        day, hour = t.date(), t.hour % 12 or 12
        part = "凌晨" if t.hour < 6 else "早上" if t.hour < 11 else "中午" if t.hour < 13 else "下午" if t.hour < 18 else "晚上"
    gap = (day - datetime.fromtimestamp(now).date()).days
    if part == "晚上" and gap in (-1, 0, 1):  # -1：刚过零点，四舍五入回到 12 点整
        return f"{'明晚' if gap == 1 else '今晚'} {hour} 点"
    head = {0: "今天", 1: "明天", 2: "后天"}.get(gap, f"{day.month} 月 {day.day} 日")
    return f"{head}{part} {hour} 点"


def day(at, now):
    """重置时间：今明两天说到几点，再往后说日期。"""
    t = datetime.fromtimestamp(at)
    return clock(at, now) if (t.date() - datetime.fromtimestamp(now).date()).days < 2 else f"{t.month} 月 {t.day} 日 {t:%H:%M}"
