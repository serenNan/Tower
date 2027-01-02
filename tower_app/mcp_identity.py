"""MCP 宿主身份解析公共件：供 tower_mcp、todo_mcp、goal_mcp、browser 与各插件共用。"""
import http.client
import json
import os
import re
import subprocess
import urllib.request

RUNTIMES = {"claude", "codex", "opencode", "pi", "agy"}
HOST_AGENTS = {"opencode", "codex", "claude", "pi", "agy"}
# 带会话 id 的启动参数和 id 形状，值不像 id 的一律不认。只有 opencode 有：codex 的 -s 是沙箱模式，
# 它的 resume <id> 在 /new 后就过期，所以 codex（和 claude、pi）一律按 pane 查当前会话。
SESSION_ARGS = {"opencode": (r"(?:^|\s)(?:-s|--session)(?:[\s=]+)(\S+)", r"ses_\w+")}
# 宿主可能把配置里的占位符原样留在环境里（agy 不展开 ${VAR}），那不是真 pane
_PLACEHOLDER = re.compile(r"\$\{[^}]*\}")
SAFE_ID = re.compile(r"\A[A-Za-z0-9._:-]{1,200}\Z")  # 会话 id 直接当文件名，先卡形状防路径穿越
CLAUDE_SID = "CLAUDE_CODE_SESSION_ID"  # claude 会给 MCP 子进程设这个变量，且等于它自己的 transcript 名
# Claude Code 默认把 MCP 工具放进延迟加载池，模型得先调 ToolSearch 才看得到；带上这个 meta 就常驻，
# 不用改宿主的 ENABLE_TOOL_SEARCH。别的宿主不认这个键，忽略即可。
ALWAYS_LOAD = {"anthropic/alwaysLoad": True}
_ROSTER_URL = "http://127.0.0.1:8792/sessions/directory"
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _ps_command(pid):
    """返回 `<ppid> <command>`；取不到时返回空串。"""
    try:
        out = subprocess.run(
            ["ps", "-o", "ppid=,command=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def _ps_env(pid):
    """返回数据行去掉 `<pid> <tty> <stat> <time>` 后的剩余串，即「argv + 空格 + 环境」。

    `ps eww` 首行是表头，需跳过。取不到时返回 None。
    """
    try:
        out = subprocess.run(["ps", "eww", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = out.stdout.strip().splitlines()
    if len(lines) < 2:
        return None
    fields = lines[1].split(None, 4)
    if len(fields) < 5:
        return None
    return fields[4]


def _ps_argv(pid):
    """返回 `(ppid, argv)`；取不到时返回 None。用不带环境的形式拿干净 argv。"""
    try:
        out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    parts = out.stdout.strip().split(None, 1)
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]), parts[1]
    except ValueError:
        return None


def pane_env(name="HERDR_PANE_ID"):
    """环境里的 pane 号；值是未展开的 ${...} 占位符时当没有（回落 host_pane_id 去问宿主进程）。"""
    value = os.environ.get(name)
    return None if not value or _PLACEHOLDER.search(value) else value


def _is_host(argv):
    words = argv.split()
    return bool(words) and os.path.basename(words[0]).lstrip("-") in HOST_AGENTS


def _env_after_argv(pid, argv):
    """切出宿主进程 argv 之后真正的环境段；argv 与 ps 输出对不齐时返回 None（不可信）。"""
    env_tail = _ps_env(pid)
    if not env_tail or not env_tail.startswith(argv):
        return None
    return env_tail[len(argv):]


def host_pane_id(pid=None):
    """宿主（codex/opencode/claude）启动 MCP 时可能剥掉 HERDR_*，改为读宿主进程自身的环境补回。

    沿父进程链找第一个 argv[0] 是宿主的进程，从宿主进程的 `ps eww` 输出里取
    HERDR_PANE_ID。只在 argv 之后的环境段匹配，防止进程在 argv 里塞假值冒充。
    """
    current = os.getppid() if pid is None else pid
    seen = set()
    for _ in range(8):
        if current in seen or current <= 1:
            return None
        seen.add(current)
        argv_info = _ps_argv(current)
        if argv_info is None:
            return None
        ppid, argv = argv_info
        if _is_host(argv):
            # 宿主进程就是身份终点：读它的环境，取不到 pane 就返回 None（不越权再往上找）。
            rest = _env_after_argv(current, argv)
            if rest:
                match = re.search(r"(?:^|\s)HERDR_PANE_ID=(\S+)", rest)
                if match:
                    value = match.group(1).strip("'\"")
                    if value:
                        return value
            return None
        current = ppid
    return None


def parent_session_id(pid=None):
    """只在 opencode 宿主进程自己的命令行里取会话 id，供未传环境变量时兜底。

    只认 argv[0] 是宿主的进程，避免任意进程在参数里塞 `-s <别人 sid>` 冒充身份。
    """
    current = os.getppid() if pid is None else pid
    seen = set()
    for _ in range(8):
        if current in seen or current <= 1:
            return None
        seen.add(current)
        line = _ps_command(current)
        if not line:
            return None
        parts = line.split(None, 1)
        if len(parts) != 2:
            return None
        ppid, command = parts
        try:
            current = int(ppid)
        except ValueError:
            return None
        executable = os.path.basename(command.split()[0]).lstrip("-")
        if executable not in SESSION_ARGS:
            continue
        pattern, shape = SESSION_ARGS[executable]
        for match in re.finditer(pattern, command):
            value = match.group(1).strip("'\"")
            if re.fullmatch(shape, value):
                return value
    return None


def resolve_session(session_id, transport, pane_id=None, parent_pid=None):
    """显式 sid 优先；其次父进程自带 sid；最后按继承 pane 的唯一发现记录绑定。"""
    if session_id is not None:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("--session / TOWER_AGENT_SESSION 不能为空")
        return session_id.strip()
    inherited = parent_session_id(parent_pid)
    if inherited:
        return inherited
    if not pane_id:
        raise ValueError("需要 --session、TOWER_AGENT_SESSION、继承的 HERDR_PANE_ID，或可从父进程解析会话 id")
    rows = transport.snapshot() if transport is not None else None
    if rows is None:
        raise ValueError("会话发现不可用，无法按 HERDR_PANE_ID 绑定；可显式提供 --session")
    matches = [row for row in rows if row.get("pane") == pane_id
               and row.get("runtime") in RUNTIMES
               and isinstance(row.get("session_id"), str) and row["session_id"]]
    if len(matches) != 1:
        raise ValueError("HERDR_PANE_ID 未匹配唯一真实会话；请提供 --session")
    return matches[0]["session_id"]


class CoreTransport:
    """无消息插件时的轻量名单兜底：只读本机 Tower 名单，供待办、任务、浏览器核对身份。"""

    def roster(self):
        try:
            with _LOCAL.open(_ROSTER_URL, timeout=3) as reply:
                view = json.load(reply)["view"]
            return [{"session_id": row["sid"], "name": row["name"], "runtime": row["agent"], "pane": row["pane"]}
                    for row in (*view["candidates"], view["session"]) if row]
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            return []

    def snapshot(self):
        return self.roster() or None


def transport():
    """会话名单：消息插件开着用它的，没有就用本机兜底。"""
    from .features.web.core import mirror_plugins

    return mirror_plugins.ask("mcp.transport", default=None, safe=True) or CoreTransport()


def _parent_is_claude(pid=None):
    """MCP 子进程的直接父进程是不是 claude。
    CLAUDE_CODE_SESSION_ID 会被子进程继承：在 claude 会话的 shell 里起的 codex/pi，它们的 MCP 子进程
    也带着 claude 的 id，认了就会把清单串到 claude 名下。所以只在直系父进程是 claude 时才认这个变量。"""
    argv_info = _ps_argv(os.getppid() if pid is None else pid)
    if argv_info is None:
        return False
    argv = argv_info[1].split()
    return bool(argv) and "claude" in os.path.basename(argv[0]).lstrip("-").lower()


def session_of(session_id, pane_id=None, parent_pid=None, claude_sid=None):
    """显式 sid 优先，其次 claude 自报的会话 id，再次父进程自带 sid；都拿不到抛 ValueError（不写文件）。"""
    if session_id is not None:
        return resolve_session(session_id, None, None)
    reported = os.environ.get(CLAUDE_SID) if claude_sid is None else claude_sid
    if reported and SAFE_ID.match(reported) and _parent_is_claude(parent_pid):
        return reported
    inherited = parent_session_id(parent_pid)
    if inherited:
        return inherited
    if pane_id:
        return resolve_session(None, transport(), pane_id)
    raise ValueError("拿不到会话 id：请用 --session 或 TOWER_AGENT_SESSION 指定")


def require(session_id):
    """工具入口用：resolve() 没给出 id 时先说清「拿不到会话 id」，别落到「会话 id 不合法：None」。"""
    if session_id is None or (isinstance(session_id, str) and not session_id.strip()):
        raise ValueError("拿不到会话 id：请用 --session 或 TOWER_AGENT_SESSION 指定")
    return session_id
