"""Codex 终端底栏解析：模型、思考档位、周额度。"""
import re

QTY = r"\d{1,3}"
# 模型 [effort] · 项目 · 分支 · Context N% used · weekly N% left · Main …；effort 可缺（不能把 Sol 当 effort）
CODEX = re.compile(r"^((?:(?! [a-z]+ ·).)+?)(?: ([a-z]+))? · [^·]* · [^·]* · Context " + QTY + r"% used · weekly (" + QTY + r")% left · Main(?: [^·]*)?$")
CONTROL = re.compile(r"^(?:← for agents · )?\? for shortcuts(?:\s+⚠ \d+ warnings? · f2 to view)?$")


def _pct(n):
    n = int(n)
    return n if 0 <= n <= 100 else None


def _quota(n, kind):
    p = _pct(n)
    return {"pct": p, "kind": kind} if p is not None else None


def status(lines):
    """最末一行必须是 Codex 的固定 footer；否则 None（不搜正文兜底）。"""
    if lines and CONTROL.fullmatch(lines[-1].strip()):
        lines = lines[:-1]
    if not lines:
        return None
    m = CODEX.match(lines[-1].strip())
    if not m:
        return None
    p = _pct(m.group(3))
    # 终端底栏写「weekly N% left」，看板各处按「已用」展示（与 Claude 一致）：折成已用百分比。
    return {"model": m.group(1).strip(), "effort": m.group(2), "five": None,
            "seven": _quota(100 - p, "used") if p is not None else None, "source": "terminal"}
