"""Antigravity 终端最末一行固定底栏：模型、档位、权限模式。

样本（实测）：`? for shortcuts        auto · Gemini 4 Neon · medium`；在跑时左半是 `esc to cancel`，
有排队消息时是 `Press up to edit queued messages`。左半之后用 `·` 分段：模型、档位，末尾还可能多出别的段
（后台任务、子代理），只取前两段，多一段也不判成读不出。只认最末行，不搜正文。"""
import re

STATUS = re.compile(r"^(?:\? for shortcuts|esc to cancel|Press up to edit queued messages)\b[^·]*\s·\s*(.+)$")
MODE = re.compile(r"^\s*(?:\? for shortcuts|esc to cancel|Press up to edit queued messages)\s+([a-z][a-z0-9 -]{0,24}?)\s+·\s+.+$", re.I)
EFFORTS = ("low", "medium", "high", "xhigh", "minimal", "max")
LABELS = {"default": "默认", "auto": "自动模式", "plan": "计划模式", "accept-edits": "自动接受改动",
          "accept edits": "自动接受改动", "bypass": "跳过授权", "yolo": "跳过授权"}


def status(lines):
    """-> {"model", "effort", …}；档位段不是已知档位词就当它是尾段，effort 为 None；不是底栏返回 None。"""
    m = STATUS.match(lines[-1].strip()) if lines else None
    segments = [s.strip() for s in m.group(1).split("·") if s.strip()] if m else []
    if not segments:
        return None
    effort = segments[1].lower() if len(segments) > 1 and segments[1].lower() in EFFORTS else None
    return {"model": segments[0], "effort": effort, "five": None, "seven": None, "source": "terminal"}


def mode(screen):
    """读屏文字 -> {"mode": 原文, "label": 中文}；最末非空行不是底栏返回 None。"""
    lines = [x for x in (screen or "").splitlines() if x.strip()]
    m = MODE.match(lines[-1]) if lines else None
    if not m:
        return None
    name = " ".join(m.group(1).lower().split())
    return {"mode": name, "label": LABELS.get(name, name)}
