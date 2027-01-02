"""mirror_agy_parse.py — 解析 agy 的 `/usage` 面板文本（纯函数，不碰 herdr、不读写文件）。

真面板是三层版式：
    GEMINI MODELS
      Weekly Limit Remaining
        [████████░░] 94.90%
        Refreshes in 167h 9m
所以按行扫描：组名换组、字段名记住这一档、等到百分比那一行才落数，重置时间同行或下一行都认。
`Quota available` 表示这档没有重置时间（已满额）。
"""
import re
import time

GROUPS = ("gemini", "claude_gpt", "argon")
HEADS = (("CLAUDE AND GPT MODELS", "claude_gpt"), ("GEMINI 4 ARGON", "argon"), ("GEMINI MODELS", "gemini"))
_FIELD = re.compile(r"^[\s│|>]*(?:gemini 4 argon\s+)?(five hour limit remaining|weekly limit remaining|weekly limit)", re.I)
_PCT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_DUR = re.compile(r"Refreshes in\s+((?:\d+\s*[dhms]\s*)+)", re.I)
_UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _clean(text):
    return _ANSI.sub("", str(text or ""))


def _head(line):
    """只认行首组标题，避免正文说明行（如 `Models within this group: Gemini 4 Neon, Gemini 4 Argon`）误切组。"""
    up = line.lstrip("│|> \t").upper()
    for mark, group in HEADS:
        if up.startswith(mark):
            return group
    return None


def _tail(line, group):
    """组名同一行后面还剩的部分（`GEMINI MODELS Weekly Limit Remaining …` 这种紧凑版式）。"""
    up = line.upper()
    for mark, g in HEADS:
        i = up.find(mark)
        if i >= 0 and g == group:
            return line[i + len(mark):]
    return ""


def _duration(line):
    """`Refreshes in 167h 9m` -> 秒；认不出返回 None。"""
    m = _DUR.search(line)
    if not m:
        return None
    total = sum(int(n) * _UNITS[u] for n, u in re.findall(r"(\d+)\s*([dhms])", m.group(1)))
    return total or None


def _field(line):
    """这一行点名的额度档：five_hour / weekly；不是字段行返回 None。

    必须行首命中（真面板字段名独占一行，面板底部的「models share a weekly limit」说明行不算）。
    """
    m = _FIELD.match(line)
    if not m:
        return None
    return "five_hour" if m.group(1).lower().startswith("five") else "weekly"


def parse_usage(text, now=None):
    """/usage 面板文本 -> {组: {"weekly"|"five_hour": {remaining, used, resets_at}}}；一个有效百分比都没有返回 None。"""
    now = time.time() if now is None else now
    out, group, field, wait_reset = {}, None, None, None
    for raw in _clean(text).splitlines():
        line = raw.strip()
        if not line or set(line) <= set("─-│ "):
            continue
        head = _head(line)
        if head:
            group, field, wait_reset = head, None, None
        if not group:
            continue
        key = _field(line) or (_field(_tail(line, group)) if head else None)
        if key:
            field = key
        left = _duration(line)
        if wait_reset and left:            # 重置时间另起一行：补到上一个字段
            cell = out.get(wait_reset[0], {}).get(wait_reset[1])
            if isinstance(cell, dict) and not cell["resets_at"]:
                cell["resets_at"] = now + left
            wait_reset = None
            continue
        if not field:
            continue
        m = _PCT.search(line)
        if not m:
            continue                        # 进度条那行还没到百分比
        try:
            remaining = round(float(m.group(1)), 2)
        except ValueError:
            continue
        if not 0 <= remaining <= 100:
            continue
        cell = out.setdefault(group, {})
        if field in cell:                   # 同组同档只取第一处
            field = None
            continue
        idle = "quota available" in line.lower()
        cell[field] = {"remaining": remaining, "used": round(100 - remaining, 2),
                       "resets_at": None if idle else (now + left if left else None)}
        wait_reset = None if (idle or left) else (group, field)
        field = None
    return out or None


def group_for_model(model):
    """模型 ID -> 额度组：argon / claude_gpt / gemini；空模型返回 None。"""
    m = str(model or "").strip().lower()
    if not m:
        return None
    if "argon" in m or "g1-pro" in m:
        return "argon"
    if "claude" in m or "gpt" in m:
        return "claude_gpt"
    return "gemini"
