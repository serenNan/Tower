"""mirror_act.py — 从 iPad/手机给会话发「停止」：只发一个 esc 键，且只在会话状态是「在跑」时。"""
import subprocess

import tower_app.features.sessions.ai as ai

WORKING = "在跑"


def stop(pane):
    """pane dict（None=不存在）-> (状态码, 说明)。不在跑不发键，回 409。"""
    if not pane:
        return 404, "找不到这个会话"
    if why := ai.no_stop(pane):
        return 403, why
    if pane.get("source") == "desktop":
        return ai.call(pane, "desktop_stop", pane, default=(403, "这个桌面会话暂不支持从网页停止"))
    if pane.get("readonly"):
        return 403, "桌面会话只读，请在原应用中操作"
    if pane.get("status") != WORKING:
        return 409, "会话没在跑，不用停"
    try:
        r = subprocess.run(["herdr", "pane", "send-keys", pane["id"], "esc"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return 502, "herdr 没响应"
    return (202, "已发送停止") if r.returncode == 0 else (502, "发送失败")
