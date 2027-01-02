"""mirror_key.py — 网页向会话转发少数几个键（POST /s/<pane>/key）。
键名白名单、最多 4 个、只对写了 KEYS 的接入插件、列表参数直调 herdr（不经 shell）。
{"key": "esc"} 或 {"seq": ["esc", "esc"]}。
{"key": "send_now"}（兼容旧 {"key": "ctrl+enter"}）是「立即发送」：统一读各 AI 插件登记的 SEND_NOW_KEY 键序列，只在会话在跑时单独放行。"""
import subprocess

import tower_app.features.sessions.ai as ai

ALLOWED = {"esc", "up", "down", "shift+tab", "tab", *"123456789"}
MAX_SEQ = 4
SEND_NOW = "send_now"
SEND_NOW_ALIASES = {"send_now", "ctrl+enter"}


def _send_now_keys(pane):
    """读取插件声明的立即发送键序列 -> tuple[str, ...] | None。"""
    val = ai.fact(pane, "SEND_NOW_KEY", False)
    if val is True:
        return ("ctrl+enter",)
    if isinstance(val, str) and val:
        return (val,)
    if isinstance(val, (tuple, list)) and val and all(isinstance(k, str) and k for k in val):
        return tuple(val)
    return None


def parse(d):
    """请求体 -> 键名列表；形状不对返回 None。"""
    if isinstance(d, dict) and set(d) == {"key"} and isinstance(d["key"], str):
        return [d["key"]]
    if isinstance(d, dict) and set(d) == {"seq"} and isinstance(d["seq"], list):
        return d["seq"]
    return None


def send(pane, keys):
    """pane dict（None=不存在）+ 键名列表 -> (状态码, 说明)。"""
    if not pane:
        return 404, "找不到这个会话"
    if pane.get("status") == "等确认":
        return 409, "会话在等确认，请用确认框上的按钮"  # 确认框上的方向键/数字键/shift+tab 会替用户选，只能走 choose 的复核
    if isinstance(keys, list) and len(keys) == 1 and keys[0] in SEND_NOW_ALIASES:
        target = _send_now_keys(pane)
        if not target:
            return 403, ai.no_stop(pane) if ai.lost(pane) else "这个工具不支持立即发送"
        if pane.get("status") != "在跑":
            return 409, "会话没在忙，消息已经读到了"
        send_seq = target
    else:
        if not ai.fact(pane, "KEYS", False):
            return 403, ai.no_stop(pane) if ai.lost(pane) else "这个工具不支持从网页按键"
        if not (isinstance(keys, list) and 0 < len(keys) <= MAX_SEQ and all(isinstance(k, str) and k in ALLOWED for k in keys)):
            return 400, "bad request"
        send_seq = tuple(keys)
    try:
        r = subprocess.run(["herdr", "pane", "send-keys", pane["id"], *send_seq], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return 502, "herdr 没响应"
    return (202, "已发送") if r.returncode == 0 else (502, "发送失败")
