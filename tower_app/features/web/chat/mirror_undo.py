"""mirror_undo.py — 网页 Esc 取回（POST /s/<pane>/undo {"text": 刚发的话, "claimed": bool}）。
各家通用（接入插件写了 input_text 的也行），读屏一律带 ANSI 去掉灰色占位字。实测三种情况：
 (a) 刚发出未出输出：CLI 把原文回填进终端输入框 -> 对得上就清掉残留（不重复发 esc），原文还给网页；
 (b) 已确认停止、本轮还没回复：不再发 esc，只把原文还给网页（restored=False，前端照样填回空输入框）；
 (c) 已出输出后 Esc：发一个 esc 打断，对话里留着，原文还给网页。
输入框里是别的字（有人在 Mac 上打）不清，回 409。不用 ctrl+c / ctrl+d。
claimed=True 表示前端已经先发过 /stop，本函数只负责取回与清残留，不再补 esc。"""
import json
import re
import subprocess
import time

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_draft as mirror_draft

MAX_TEXT = 4000
TRIES = 3
GAP = 0.05
BOXES = {}


def read_screen(pid):
    """带 ANSI 读屏（不用 mirror_approve.read_screen：它读纯文本，灰色占位建议会被当成草稿）。"""
    try:
        r = subprocess.run(["herdr", "pane", "read", pid, "--source", "visible", "--ansi"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _keys(pid, *keys):
    try:
        return subprocess.run(["herdr", "pane", "send-keys", pid, *keys], capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _norm(s):
    return re.sub(r"\s+", "", s)


def _box(pid, parser, read=None):
    """有字立即处理；空框需连续五帧，不能凭历史 Interrupted 判断 Esc 已完成。"""
    read = read or read_screen
    empty = 0
    for n in range(5):
        box = parser(read(pid))
        if box:
            return box
        empty = empty + 1 if box == "" else 0
        if empty >= 5:
            return ""
        if n < 4:
            time.sleep(GAP)
    return None


def clear_box(pid, read=None, expected=None, parser=None):
    """先读屏确认，再移行尾清当前行；未知、他人输入或清不完均拒绝继续。"""
    read = read or read_screen
    parser = parser or mirror_draft.input_text
    original = expected
    for n in range(TRIES):
        box = parser(read(pid))
        if box is None:
            return False
        if not box:
            return True
        if original is None:
            original = box
        if (n == 0 and _norm(original) != _norm(box)) or not _norm(original).startswith(_norm(box)):
            return False
        if not _keys(pid, "ctrl+e", "ctrl+u"):
            return False
        time.sleep(GAP)
    return parser(read(pid)) == ""


def undo(pane, text, claimed=False):
    if not pane:
        return 404, "找不到这个会话"
    parser = BOXES.get(pane.get("agent")) or ai.fact(pane, "input_text")
    if parser is None:
        return 403, ai.no_stop(pane) if ai.lost(pane) else "这个工具不能从网页撤回，请在终端操作"
    if not (isinstance(text, str) and text.strip() and len(text) <= MAX_TEXT):
        return 400, "bad request"
    if not claimed and pane.get("status") != "在跑":
        return 409, "会话没在跑，撤不回；要退回到某条消息请双击 Esc"
    with mirror_draft.pane_lock(pane["id"]):
        mirror_draft.mark_undo(pane["id"])
        return _undo(pane["id"], text, parser, claimed)


def _restored(text):
    return 200, json.dumps({"text": text, "restored": True, "stopped": True})


def _undo(pid, text, parser, claimed):
    """先按「框里已是原文」判：CLI 回填就只清残留，不补 esc。框空时再看 claimed：已停过就直接还原文，
    否则才发 esc 打断。框里是别的字一律不动。"""
    box = _box(pid, parser)
    if box is None:
        return 409, "读不到终端输入框，无法确认撤回，请重试或到 Mac 上处理"
    if box and _norm(box) == _norm(text):
        # CLI 已把原文回填进输入框：不再发 esc（会打断别的），只清残留并把原文还给网页
        return _restored(text) if clear_box(pid, expected=box, parser=parser) else (409, "终端输入框没清掉，请到 Mac 上处理")
    if box:
        return 409, "终端输入框里是别的字，没动它，请到 Mac 上处理"
    if claimed:
        # 已确认停止、输入框是空的：本轮还没回复，原文直接还给网页（前端只在空草稿时填）
        return 200, json.dumps({"text": text, "restored": False, "stopped": True})
    if not _keys(pid, "esc"):
        return 502, "发送失败"
    box = _box(pid, parser)
    if box is None:
        return 409, "读不到终端输入框，无法确认撤回，请重试或到 Mac 上处理"
    if not box:
        return 200, json.dumps({"text": text, "restored": False, "stopped": True})
    if _norm(box) != _norm(text):
        return 409, "终端输入框里是别的字，没动它，请到 Mac 上处理"
    return _restored(text) if clear_box(pid, expected=box, parser=parser) else (409, "终端输入框没清掉，请到 Mac 上处理")
