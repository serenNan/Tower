"""极轻标准库 stdio ↔ Unix socket 转发壳（无 Go 编译产物时的回退实现）。

刻意不导入任何 tower_app / tower_plugins 模块，保持单进程常驻约 6 MB。
按需拉起共享后台服务 tower_app.mcp_daemon；守护重启时自动重连并补发
notifications/tools/list_changed；若守护无法拉起则直接回退单进程 tower_mcp。"""
import json
import os
import socket
import subprocess
import sys
import threading
import time

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LIST_CHANGED = '{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}\n'


def _clean_pane(val):
    if not val:
        return None
    s = val.strip()
    return None if not s or "${" in s else s


def _parse_args(argv):
    opts = {"session": os.environ.get("TOWER_AGENT_SESSION"),
            "db": os.environ.get("TOWER_AGENT_MESSAGES_DB"),
            "sock": os.environ.get("TOWER_MCP_SOCK") or os.path.join(_REPO_ROOT, ".local", "tower-mcp.sock"),
            "repo": _REPO_ROOT,
            "python": sys.executable}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--session", "--db", "--sock", "--repo", "--python") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
            continue
        i += 1
    return opts


def _fallback_direct(opts, raw_argv):
    env = dict(os.environ, TOWER_MCP_DIRECT="1")
    cmd = [opts["python"], "-c",
           f"import sys; sys.path.insert(0, {opts['repo']!r}); from tower_app.tower_mcp import main; raise SystemExit(main())"]
    for flag in ("--session", "--db"):
        if flag in raw_argv:
            idx = raw_argv.index(flag)
            if idx + 1 < len(raw_argv):
                cmd.extend([flag, raw_argv[idx + 1]])
    os.execve(opts["python"], cmd, env)


_SESSION_ENV_KEYS = (
    "HERDR_PANE_ID",
    "HERDR_TERMINAL_ID",
    "HC_TERMINAL_ID",
    "CLAUDE_CODE_SESSION_ID",
    "TOWER_AGENT_SESSION",
    "TOWER_AGENT_MESSAGES_DB",
)


def _spawn_daemon(opts):
    cmd = [opts["python"], "-c",
           f"import sys; sys.path.insert(0, {opts['repo']!r}); from tower_app.mcp_daemon import main; raise SystemExit(main())",
           "--sock", opts["sock"]]
    env = {k: v for k, v in os.environ.items() if k not in _SESSION_ENV_KEYS}
    try:
        subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError:
        pass


def _connect_once(sock_path, hello):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5.0)
    try:
        s.connect(sock_path)
        s.sendall((json.dumps(hello, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = bytearray()
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                raise OSError("daemon closed during hello")
            buf += chunk
        line = buf.split(b"\n", 1)[0]
        reply = json.loads(line.decode("utf-8", "replace"))
        if not isinstance(reply, dict) or reply.get("_tower_ok") != 1:
            raise OSError(str(reply.get("_tower_err", "hello rejected")))
        s.settimeout(None)
        return s, bytes(buf.split(b"\n", 1)[1])
    except Exception:
        s.close()
        raise


def _connect_or_start(opts, hello, timeout=5.0):
    deadline = time.monotonic() + timeout
    spawned = False
    while True:
        try:
            return _connect_once(opts["sock"], hello)
        except OSError:
            if not spawned:
                _spawn_daemon(opts)
                spawned = True
            if time.monotonic() >= deadline:
                return None, b""
            time.sleep(0.05)


def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    opts = _parse_args(raw_argv)
    if os.environ.get("TOWER_MCP_DIRECT") == "1" or os.environ.get("TOWER_MCP_SELFTEST"):
        _fallback_direct(opts, raw_argv)

    hello = {
        "_tower_hello": 1,
        "pane_id": _clean_pane(os.environ.get("HERDR_PANE_ID")),
        "parent_pid": os.getppid(),
        "claude_sid": os.environ.get("CLAUDE_CODE_SESSION_ID") or "",
        "session": opts["session"],
        "db": opts["db"],
    }

    sock, leftover = _connect_or_start(opts, hello, timeout=5.0)
    if sock is None:
        _fallback_direct(opts, raw_argv)

    out_lock = threading.Lock()
    conn_lock = threading.Lock()
    stop_event = threading.Event()
    state = {"sock": sock, "initialized": False}

    def write_stdout(text):
        with out_lock:
            try:
                sys.stdout.write(text)
                sys.stdout.flush()
            except BrokenPipeError:
                stop_event.set()

    def reconnect(old):
        with conn_lock:
            if stop_event.is_set():
                return None, b""
            if state["sock"] is not old and state["sock"] is not None:
                return state["sock"], b""
            try:
                old.close()
            except OSError:
                pass
            new_sock, extra = _connect_or_start(opts, hello, timeout=5.0)
            if new_sock is None:
                stop_event.set()
                return None, b""
            state["sock"] = new_sock
            if state["initialized"]:
                write_stdout(_LIST_CHANGED)
            return new_sock, extra

    def reader():
        cur_sock = sock
        buf = bytearray(leftover)
        while not stop_event.is_set():
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                write_stdout(line.decode("utf-8", "replace") + "\n")
            try:
                chunk = cur_sock.recv(65536)
            except OSError:
                chunk = b""
            if chunk:
                buf += chunk
                continue
            if stop_event.is_set():
                break
            cur_sock, extra = reconnect(cur_sock)
            if cur_sock is None:
                break
            buf = bytearray(extra)

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    try:
        for raw in sys.stdin:
            if stop_event.is_set():
                break
            if '"initialize"' in raw:
                state["initialized"] = True
            data = raw.encode("utf-8")
            for attempt in range(2):
                with conn_lock:
                    cur = state["sock"]
                try:
                    cur.sendall(data)
                    break
                except OSError:
                    if attempt == 1:
                        stop_event.set()
                        break
                    new_sock, _ = reconnect(cur)
                    if new_sock is None:
                        break
    finally:
        stop_event.set()
        with conn_lock:
            try:
                state["sock"].close()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
