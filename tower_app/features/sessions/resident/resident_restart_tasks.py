"""定时任务清单：交接书里的「## 定时任务」段，与 /exit 的「Background work is running」框逐项核对。

为什么退出前必须核：选「Exit and stop tasks」会把这些定时任务停掉，新会话得按清单重建。
所以清单两头都要真：交接书写全（时间规则+时区、执行内容、身份），/exit 框里每一条都能对上，
且数量一致（不增不减不重复）。认不出的任务、空清单、伪围栏、选项变化一律保留旧会话。
"""
import re
from datetime import datetime
from pathlib import Path

HEAD = "Background work is running"
STOP_LINE = "The following will stop when you exit:"
OPTIONS = ("Exit and stop tasks", "Move to background and exit", "Stay")
FOOTER = "enter to confirm · esc to cancel"  # 按小写比：2.1.357 起改成了小写
SEPARATOR = re.compile("▔{3,}")
ITEM_KIND = "scheduled task"
SECTION = "## 定时任务"
NONE_LINES = {"无", "无。"}
ENTRY = re.compile(r"^-\s*(\S.*)$")
DAILY = re.compile(r"^每天\s*(\d{1,2}):(\d{2})\s*[（(]\s*([^）)]+?)\s*[）)]$")
INTERVAL = re.compile(r"^每\s*(\d+)\s*分钟\s*[（(]\s*([^）)]+?)\s*[）)]$")
FRAME_DAILY = re.compile(r"^[Ee]very day at (\d{1,2}):(\d{2}) (AM|PM)$")
FRAME_INTERVAL = re.compile(r"^[Ee]very (\d+) minutes?$")
OPTION = re.compile(r"^(❯ )?(\d+)\. (.+)$")


def _offset_minutes(zone):
    """时区名 -> 当前 UTC 偏移分钟；认不出的时区返回 None（不能凭猜测换算）。"""
    name = str(zone or "").strip()
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        got = datetime.now(ZoneInfo(name)).utcoffset()
    except Exception:  # 未安装 zoneinfo / 未知时区名
        return None
    return None if got is None else int(got.total_seconds() // 60)


def local_offset_minutes():
    """本机当前 UTC 偏移分钟：框里的时间按本机时区印，交接书的时区必须换算到同一偏移。"""
    got = datetime.now().astimezone().utcoffset()
    return int(got.total_seconds() // 60)


def _minutes(hour, minute, ampm=""):
    hour = int(hour) % 12 + (12 if ampm.upper() == "PM" else 0) if ampm else int(hour)
    if not 0 <= hour <= 23 or not 0 <= int(minute) <= 59:
        return None
    return hour * 60 + int(minute)


def _section_lines(text):
    lines = str(text or "").splitlines()
    for index, line in enumerate(lines):
        if line.strip() != SECTION:
            continue
        out = []
        for row in lines[index + 1:]:
            if row.lstrip().startswith("## "):
                break
            out.append(row)
        return out
    return None


def parse_tasks(text, where="交接书"):
    """交接书的「## 定时任务」段 -> [{rule, label, identity, tz}]；格式不合规抛 ValueError。

    每行写全四要素：时间规则（时区）· 执行内容 · 身份，才能和现场框逐项对上。
    """
    rows = _section_lines(text)
    if rows is None:
        raise ValueError(f"{where}缺少「{SECTION}」段")
    out = []
    for row in rows:
        line = row.strip()
        if not line:
            continue
        if not out and line in NONE_LINES:
            return []
        body = ENTRY.match(line)
        if not body:
            raise ValueError(f"定时任务行格式不对：{line[:40]}")
        fields = [part.strip() for part in body.group(1).split("·")]
        if len(fields) != 3 or not all(fields):
            raise ValueError(f"定时任务行要写「时间规则（时区）· 执行内容 · 身份」：{line[:40]}")
        rule_text, label, identity = fields
        daily, interval = DAILY.match(rule_text), INTERVAL.match(rule_text)
        if daily:
            rule, tz = ("daily", _minutes(daily.group(1), daily.group(2))), daily.group(3)
        elif interval:
            rule, tz = ("interval", int(interval.group(1))), interval.group(2)
        else:
            raise ValueError(f"定时任务的时间规则认不出（只支持「每天 HH:MM（时区）」"
                             f"「每 N 分钟（时区）」）：{rule_text[:40]}")
        if rule[1] is None or rule[1] <= 0:
            raise ValueError(f"定时任务的时间不合法：{rule_text[:40]}")
        out.append({"rule": rule, "label": label, "identity": identity, "tz": tz})
    if not out:
        raise ValueError(f"{where}的「{SECTION}」段是空的（没有任务请写「无」）")
    return out


def from_handoff(path, where="交接书"):
    """读交接书的定时任务清单；读不到或格式不合规抛 ValueError（附原因，不猜）。"""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ValueError(f"读不到{where}（{path}）：{error}") from error
    return parse_tasks(text, where=where)


def has_frame(text):
    return any(line.strip() == HEAD for line in str(text or "").splitlines())


def _frame_rule(text):
    token = " ".join(text.split())
    daily, interval = FRAME_DAILY.match(token), FRAME_INTERVAL.match(token)
    if daily:
        return ("daily", _minutes(daily.group(1), daily.group(2), daily.group(3)))
    if interval:
        return ("interval", int(interval.group(1)))
    return None


def _frame_item(line):
    prefix = ITEM_KIND + " · "
    if not line.startswith(prefix):
        return None
    rule_text, _, label = line[len(prefix):].partition(" · ")
    # 规则认不出时 rule 为 None：框里确实有这条任务，只是对不上，交给 verify_items 拒。
    return {"rule": _frame_rule(rule_text), "label": label.strip()}


def frame(text):
    """现场框 -> {items, selected}；不是这个框或结构有任何不确定返回 None。"""
    lines = str(text or "").splitlines()
    starts = [i for i, line in enumerate(lines) if SEPARATOR.fullmatch(line.strip())]
    if not starts:
        return None
    start = starts[-1]
    if sum(line.lstrip().startswith(("```", "~~~")) for line in lines[:start]) % 2:
        return None  # 框在代码围栏里：多半是复制的示例，不是现场活动框
    body = [line.strip() for line in lines[start + 1:] if line.strip()]
    if not body or body[0] != HEAD:
        return None
    if len(body) < 2 or body[1] != STOP_LINE:
        return None
    if any(line.startswith((">", "```", "~~~")) for line in body):
        return None
    tail = body[2:]
    if not tail or tail[-1].lower() != FOOTER:
        return None
    options, items = [], []
    for line in tail[:-1]:
        match = OPTION.match(line)
        if match:
            options.append((int(match.group(2)), match.group(3).strip(),
                            match.group(1) is not None))
            continue
        if options:
            return None  # 选项之后还有任务行：框的结构变了
        item = _frame_item(line)
        if item is None:
            return None
        items.append(item)
    # 选项必须恰好三条、编号 1/2/3 依次、文案与顺序不变、恰一个选中。
    if [number for number, _, _ in options] != list(range(1, len(OPTIONS) + 1)):
        return None
    if [label for _, label, _ in options] != list(OPTIONS):
        return None
    marked = [number for number, _, selected in options if selected]
    if len(marked) != 1:
        return None
    if not items:
        return None  # 空框：要么截断、要么根本不是真在跑后台任务，不能当作「没事可交接」
    return {"items": items, "selected": marked[0]}


def compare(got, want, where="现场框"):
    """两份清单是否同一批任务：内容与时间规则逐条对上、时区换算一致、数量不增不减不重复。

    got/want 每项 {label, rule, offset}；offset 是该项所在时区当前的 UTC 偏移分钟（认不出为 None）。
    返回 '' 表示通过，否则是给人看的中文原因。
    """
    got, want = list(got or []), list(want or [])
    if not got:
        return f"{where}里没有列出任何定时任务，不能凭「看着没任务」就过关"
    labels = [str(item.get("label") or "") for item in got]
    duplicated = sorted({label for label in labels if labels.count(label) > 1})
    if duplicated:
        return f"{where}里「{duplicated[0]}」列了不止一次，重复的任务不能靠去重蒙过去"
    for item in got:
        label = str(item.get("label") or "") or "空"
        if item.get("rule") is None:
            return f"{where}里有认不出的任务（{label}），保留旧会话"
        hits = [task for task in want if str(task.get("label") or "") == label]
        if not hits:
            return f"{where}里「{label}」不在交接书清单里，先让会话把它写进交接书再换代"
        if not any(task.get("rule") == item["rule"] for task in hits):
            return f"交接书里「{label}」的时间规则与{where}不一致"
        if not any(task.get("offset") == item.get("offset") for task in hits):
            zones = "、".join(sorted({str(task.get("tz") or task.get("offset")) for task in hits}))
            return f"交接书里「{label}」的时区（{zones}）与本机时区不一致，算不准触发时间"
    if len(got) != len(want):
        extra = [str(task.get("label") or "") for task in want
                 if str(task.get("label") or "") not in set(labels)]
        tail = f"（交接书里还写了「{'、'.join(extra)}」）" if extra else ""
        return (f"{where}有 {len(got)} 项、交接书清单有 {len(want)} 项，数量不一致{tail}；"
                "多了要写进交接书，少了不能算交接完")
    return ""


def verify_items(board, declared):
    """退出框内每一条是否都在交接书里（同内容、同规则、同时区，数量一致）。返回 '' 或原因。"""
    items = (board or {}).get("items") or []
    got = [{"label": item.get("label"), "rule": item.get("rule"),
            "offset": local_offset_minutes()} for item in items]
    want = [{"label": task.get("label"), "rule": task.get("rule"),
             "tz": task.get("tz"), "offset": _offset_minutes(task.get("tz"))}
            for task in declared or []]
    return compare(got, want, where="退出框")


def recheck(got, declared):
    """新会话重建后重列的全量清单是否与交接前一致（同一批任务，不缺不重）。"""
    want = [{"label": task.get("label"), "rule": task.get("rule"),
             "tz": task.get("tz"), "offset": _offset_minutes(task.get("tz"))}
            for task in declared or []]
    have = [{"label": task.get("label"), "rule": task.get("rule"),
             "tz": task.get("tz"), "offset": _offset_minutes(task.get("tz"))}
            for task in got or []]
    return compare(have, want, where="重建后重列的清单")
