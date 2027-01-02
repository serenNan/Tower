"""msg.py say：一条命令把文字直接打进对方终端，不入库、不走桥、没有投递状态机。

直发的代价（用户已接受）：对方离线就等于丢，对方输入框里已有草稿会和信封拼在一起。
命令返回码就是结论——0 已提交，非 0 失败。
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from tower_app.features.web.core import fail_log, safe_save
from tower_app.features.web.core.mirror_peer_envelope import (
    FROM,
    FROM_PANE,
    REPLY,
    _HEAD,
    _PRE,
    _REPLY_HEAD,
    _REPLY_LINE,
    _REPLY_TAIL,
    _SHELL,
    _unwrap,
    envelope,
    parse_envelope,
    unwrap_paste,
)

MAX_TEXT = 4000
MARK_LIMIT = 50          # 只留最近 50 行
MARK_TTL = 24 * 3600     # 只留 1 天内的标记


def mark_path(pane, env=None):
    """本轮手发标记文件；TMPDIR 调用时现读，缺省 /tmp。"""
    env = os.environ if env is None else env
    root = Path((env.get("TMPDIR") or "").strip() or "/tmp")
    return root / "tower-say" / f"{pane}.jsonl"


def _target_pane(target, run):
    """目标写成 agent 名时取它的 pane_id；取不到（或目标就是 pane）给 None。"""
    try:
        result = run(["herdr", "agent", "get", target], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            pane = json.loads(result.stdout)["result"]["agent"]["pane_id"]
            if isinstance(pane, str) and pane.strip():
                return pane.strip()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    return None


def write_mark(pane, target, run=subprocess.run, env=None):
    """成功直发后留一行标记，供 auto_notify 判「本轮已手发给组长」。写失败一律静默。

    用 O_APPEND 追加而不是整文件重写：两个进程同时 say 时不会互相盖掉对方刚写的行。
    """
    try:
        path = mark_path(pane, env)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        row = {"ts": time.time(), "target": target, "target_pane": _target_pane(target, run)}
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        _trim(path)
    except (OSError, ValueError, TypeError):
        fail_log.note()


def _trim(path):
    """行数超限或有过期行时才重写（保留最近 MARK_LIMIT 行、一天内的）；重写失败当没做。"""
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        cutoff = time.time() - MARK_TTL
        fresh = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or not isinstance(row.get("ts"), (int, float)):
                continue
            if row["ts"] >= cutoff:
                fresh.append(line)
        if len(fresh) >= len(lines) and len(fresh) <= MARK_LIMIT:
            return  # 没坏行、没过期行、没超限：不动文件
        safe_save.write(path, "".join(line + "\n" for line in fresh[-MARK_LIMIT:]))
    except (OSError, ValueError, TypeError):
        fail_log.note()


def _name(pane, run):
    """发送方显示名：优先 pane 的终端标题，其次 pane label（agy/codex 不写终端标题），最后退回 pane 号。"""
    try:
        result = run(["herdr", "pane", "get", pane], capture_output=True, text=True, timeout=5)
        info = json.loads(result.stdout)["result"]["pane"]
        for key in ("terminal_title_stripped", "label"):
            title = info.get(key)
            if isinstance(title, str) and title.strip():
                return title.strip()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return pane


def _reason(result):
    """herdr 的失败原因：JSON 错误信封解析成 code：message，否则取 stderr 首行。"""
    raw = (result.stderr or "").strip()
    for candidate in (raw, next((line.strip() for line in raw.splitlines() if line.strip()), "")):
        if not candidate:
            continue
        try:
            error = json.loads(candidate)["error"]
            code, message = error.get("code"), error.get("message")
            if code and message:
                return f"{code}：{message}"
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    first = next((line.strip() for line in raw.splitlines() if line.strip()), "")
    return first or f"herdr 退出码 {result.returncode}"


def deliver(target, sender_pane, sender_name, text, run=subprocess.run):
    """把直发信封打进 herdr 目标（pane id 或 agent 名，原样透传）；返回 (是否提交, 失败原因)。

    直发的唯一事实就是这条命令的退出码：不重试、不推断、不落库。
    """
    if not isinstance(target, str) or not target.strip():
        raise ValueError("收件人不能为空")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("消息不能为空")
    if len(text) > MAX_TEXT:
        raise ValueError(f"消息超过 {MAX_TEXT} 字")
    dest = target.strip()
    from tower_app.features.sessions import session_gate
    ok, why, dest = session_gate.ensure_awake(dest, run=run)
    if not ok:
        return False, why
    message = envelope(sender_name, text, sender_pane)
    mark = session_gate.watch(dest, run)
    try:
        result = run(["herdr", "agent", "prompt", dest, message],
                     capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        lines = str(error).strip().splitlines()
        return False, (lines[0] if lines else "发送异常")
    if result.returncode == 0:
        if not session_gate.arrived(dest, text, mark, run):
            return False, session_gate.UNSURE + "，别直接重发"
        from tower_app.features.web.core import mirror_plugins
        mirror_plugins.ask("session.activity_touch", dest, safe=True)
        return True, ""
    return False, _reason(result)


def say(to, text, env=None, run=subprocess.run):
    """msg.py say 的外壳：自己取发送方身份，把结果打到终端并返回退出码。"""
    env = os.environ if env is None else env
    pane = (env.get("HERDR_PANE_ID") or "").strip()
    ok, error = deliver(to, pane, _name(pane, run) if pane else "未知会话", text, run)
    if ok:
        if pane:
            write_mark(pane, to.strip(), run, env)
        print(f"已发 → {to.strip()}")
        return 0
    print(f"发送失败：{error}", file=sys.stderr)
    return 1
