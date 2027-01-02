"""Claude Code 终端底栏解析：模型、5h 额度、周额度。"""
import re

import tower_app.features.sessions.claude_models as claude_models

QTY = r"\d{1,3}"
L1 = re.compile(r"^\[([^\[\]│]{1,60})\](?: │ [^│]*)* │ ⏱️? ?.*$")
L2 = re.compile(r"^◐ [│/█░▓\s]*" + QTY + r"% │ ⚡ [│/█░▓\s]*(" + QTY + r")%(?: \([^()]*\))? \| 7d: (" + QTY + r")% \([^()]*\)$")
CONTROL = re.compile(r"^⏵⏵ bypass permissions on(?: \(shift\+tab to cycle\))?(?: · \d+ shells?)?(?: · esc to interrupt)?(?: · ← \d+ agents?)?(?: · ↓ to manage)?$")


def _pct(n):
    n = int(n)
    return n if 0 <= n <= 100 else None


def _quota(n, kind):
    p = _pct(n)
    return {"pct": p, "kind": kind} if p is not None else None


def status(lines):
    """最末两行必须是 Claude 的固定 footer；否则 None（不搜正文兜底）。"""
    if lines and CONTROL.fullmatch(lines[-1].strip()):
        lines = lines[:-1]
    if len(lines) < 2:
        return None
    a, b = (x.strip() for x in lines[-2:])
    m1, m2 = L1.match(a), L2.match(b)
    if not (m1 and m2):
        return None
    model = m1.group(1).strip()  # 老版本 Claude Code 不认识的新模型显示原始编号，翻成名字
    return {"model": claude_models.name(model) or model, "effort": None, "five": _quota(m2.group(1), "used"),
            "seven": _quota(m2.group(2), "used"), "source": "terminal"}
