"""状态行补数：终端底栏读不出的项，用会话记录补上（Claude 的额度另读 claude-hud 的缓存）。

底栏不显示思考档位，且版式一变（子任务面板、多一行速度、窄窗口折行）四项就一起读不出；
模型和思考档位在会话记录每条 assistant 上都有，额度在 claude-hud 的缓存文件里，比读屏稳。
Codex 的底栏在窄窗口里会被截断（「· we…」），模型、档位和周额度在它的会话记录里都有。
其余工具由接入插件的 fill 补。"""
import math

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_status_line as mirror_status_line


def _used(pct):
    """0~100 的已用百分比（各工具共用）：非有限数、bool、越界一律夹到 0~100 后取整。"""
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not math.isfinite(pct):
        return None
    return {"pct": max(0, min(100, round(pct))), "kind": "used"}


def fill(st, pane, path):
    if ai.can(pane, "fill"):
        return ai.call(pane, "fill", st, pane, path)
    return st


def status(pane, path):
    return fill(mirror_status_line.status_line(pane), pane, path)


def status_fast(pane, path):
    """切会话首包快速状态行：不触发 3 次同步 herdr 读屏子进程，直接用会话记录与额度缓存填数；随后 /m 轮询再补终端实时值。"""
    if not isinstance(pane, dict):
        return mirror_status_line._display_st(mirror_status_line.UNKNOWN, None)
    rt = pane.get("agent")
    if ai.can(rt, "status"):
        return ai.call(rt, "status", pane)
    return fill(mirror_status_line._display_st(mirror_status_line.UNKNOWN, rt), pane, path)
