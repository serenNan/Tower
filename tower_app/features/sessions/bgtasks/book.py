"""后台任务的统一账本：各工具的规则只管往里记「启动」「结束」，不碰看板和停放。"""
import re
from collections import namedtuple

KINDS = ("command", "subagent", "monitor", "other")
STATES = ("completed", "failed", "stopped")  # 还在跑的在 open 里；过了 ttl 仍没消息的是「未知」

# ts：启动时间（秒），读不到为 None；ttl：多久没有新消息就不再当它在跑（秒），None = 只等结束消息
Task = namedtuple("Task", "id kind ts ttl label", defaults=("",))
# 一条文字规则：origin 这类文字匹配 regex 时，按 kind 记启动，或按 state 记结束。regex 用命名组 id/label/h/m/s
Rule = namedtuple("Rule", "origin regex kind state ttl", defaults=(None, None, None))

DURATION = r"(?:(?P<h>\d+)h)? ?(?:(?P<m>\d+)m)? ?(?:(?P<s>\d+)s)?"
LABEL_MAX = 200


def fresh():
    """空账本；只用内建类型，能深拷贝、能存盘。calls 给需要前后对照的工具放未配对的调用。"""
    return {"open": {}, "ended": {}, "calls": {}}


def start(book, task):
    """记一条启动；同一编号再出现只把时间往后刷；已经结束的编号不复活（通知可能先于启动读到）。"""
    if task.id in book["ended"]:
        return
    hit = book["open"].get(task.id)
    if hit is None or (task.ts is not None and (hit.ts is None or task.ts > hit.ts)):
        book["open"][task.id] = task


def end(book, tid, state="completed", reused=False, code=None):
    """记一条结束。reused：这家的编号会被后来的任务复用，只清掉、不留底。

    账本里带 "log" 的（聊天显示用），顺手记下 (任务, 终态, 退出码)。"""
    task = book["open"].pop(tid, None)
    if task and "log" in book:
        book["log"].append((task, state, code))
    if not reused:
        book["ended"][tid] = state


def clear(book, state="stopped"):
    """工具说「全部都停了」。"""
    for tid in list(book["open"]):
        end(book, tid, state)


def seconds(m):
    """DURATION 匹配 -> 秒；没写时长返回 0。"""
    h, mi, s = (int(m[g]) if m[g] else 0 for g in ("h", "m", "s"))
    return h * 3600 + mi * 60 + s


def apply(book, rules, origin, text, ts):
    """一段文字过一遍规则表；启动只认第一条命中的规则。"""
    for rule in rules:
        if rule.origin != origin:
            continue
        m = re.match(rule.regex, text)
        if not m:
            continue
        got = m.groupdict()
        if rule.state:
            end(book, got["id"], rule.state)
        else:
            ttl = rule.ttl(m) if callable(rule.ttl) else rule.ttl
            start(book, Task(got["id"], rule.kind, ts, ttl, (got.get("label") or "").strip()[:LABEL_MAX]))
        return


def running(book, now):
    """-> (确定在跑的, 过了有效期仍没有结束消息的)。没有启动时间的判不了新旧，归后者。"""
    live, unknown = [], []
    for t in book["open"].values():
        (unknown if t.ts is None or (t.ttl and now - t.ts > t.ttl) else live).append(t)
    return live, unknown
