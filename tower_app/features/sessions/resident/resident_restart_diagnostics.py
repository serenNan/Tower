"""失败取证：只输出白名单标记和有界结构，屏幕正文与启动参数不外传。"""
import json
import re

# 失败现场只输出这些标记，屏幕正文和 stderr 原文绝不进日志。
SCREEN_MARKERS = (("Exiting worktree session", "worktree-keep-frame"),
                  ("Background work is running", "background-tasks-frame"))
# 取证只读失败现场最近的二十行，与 Keep 扫描的一百二十行分开。
MARKER_LINES = 20
# 机器错误码：只会是短的安全字符，超长或含其他字符就当没有。
MACHINE_CODE = re.compile(r"[a-z0-9_.-]{1,40}")


def machine_code(value):
    """只有限长安全字符才当机器码，否则丢弃。"""
    return value if isinstance(value, str) and MACHINE_CODE.fullmatch(value) else None


def error_code(stdout, stderr):
    """只提取 error.code；原始流内容绝不外传或写日志。"""
    for stream in (stderr, stdout):
        try:
            value = json.loads(stream)
        except (TypeError, ValueError):
            continue
        error = value.get("error") if isinstance(value, dict) else None
        if isinstance(error, dict):
            code = machine_code(error.get("code"))
            if code:
                return code
    return None


def screen_markers(text):
    """失败现场只留白名单标记，正文一律不外传。"""
    if not isinstance(text, str):
        return []
    return [marker for needle, marker in SCREEN_MARKERS if needle in text]


def snapshot_text(state):
    return json.dumps(state, ensure_ascii=False, sort_keys=True)


def marker_text(system, data):
    """失败现场的界面标记；读屏失败不影响主流程。"""
    try:
        markers = screen_markers(
            system.read_pane(data["agent"]["pane_id"], lines=MARKER_LINES))
    except (ValueError, TimeoutError, OSError):
        return ""
    return f" screen={','.join(markers)}" if markers else ""


def exit_state(system, data):
    """同一轮读取退出条件；只返回布尔值、pid/计数和观测到的目录。"""
    agent = data["agent"]
    info = system.process_info(agent["pane_id"])
    agents = system.call("agent", "list")["agents"]
    old_pid = data["process"]["pid"]
    shell_pid = info["shell_pid"]
    foreground = info["foreground_processes"]
    shells = [p for p in foreground if p.get("pid") == shell_pid]
    return {
        "old_pid": old_pid,
        "shell_pid": shell_pid,
        "fg_pgid": info["foreground_process_group_id"],
        "shell_count": len(shells),
        "old_pid_alive": system.pid_exists(old_pid),
        "old_pid_in_foreground": any(p.get("pid") == old_pid for p in foreground),
        "name_registered": any(a.get("name") == agent["name"] for a in agents),
        "pane_registered": any(a.get("pane_id") == agent["pane_id"] for a in agents),
        "shell_foreground": shell_pid == info["foreground_process_group_id"],
        "shell_unique": len(shells) == 1,
        "shell_cwd_matches": (len(shells) == 1
                              and shells[0].get("cwd") == agent["cwd"]),
        # 本次授权的例外：记原基准目录和实测 shell 目录（0/1/多个都照实），
        # 否则「新会话 cwd 与原 Claude 不同」查不出差在哪。argv 一律不记。
        "agent_cwd": agent.get("cwd"),
        "shell_cwds": [p.get("cwd") for p in shells],
    }
