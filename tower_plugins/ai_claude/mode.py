"""Claude Code 权限模式底栏解析（Shift+Tab 循环切换）。"""
import re

LABELS = {"auto mode on": "自动模式", "bypass permissions on": "跳过授权", "accept edits on": "自动接受改动", "plan mode on": "计划模式"}
BAR = re.compile(r"^\s*(?:⏵⏵|⏸)\s+(.+?)(?:\s+\(.*)?\s*$")
BOTTOM = 8  # 只看屏幕最底下几行，聊天正文里提到的不算


def mode(screen):
    """Claude 读屏文字 -> {"mode": 原文, "label": 中文}；默认模式 mode 为空；读屏失败返回 None。"""
    if not screen:
        return None
    for ln in reversed([x for x in screen.splitlines() if x.strip()][-BOTTOM:]):
        m = BAR.match(ln)
        if m:
            return {"mode": m[1], "label": LABELS.get(m[1], m[1])}
    return {"mode": "", "label": "默认"}
