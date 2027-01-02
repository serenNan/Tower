"""本机共享 Tower MCP 后台服务：全机只常驻 1 个 Python 进程，通过 Unix socket 服务所有会话转发壳。

每个客户端连接在首帧上报自己的宿主上下文（pane_id / parent_pid / claude_sid / session / db），
守护进程按连接隔离构造轻量 StdioMCP 实例并多线程并发处理 JSON-RPC 2.0 请求，避免重复加载
Python 解释器与插件模块，同时将代码热更新收归单点执行。"""
import argparse
import fcntl
import json
import os
import signal
import socket
import socketserver
import sys
import threading
import time
import uuid

from . import mcp_identity, tower_mcp
from .features.web.core import mirror_plugins as plugins
from .mcp_identity import _PLACEHOLDER, host_pane_id, resolve_session
from .mcp_refresh import SelfRefresh

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MAX_LOG_BYTES = 2 * 1024 * 1024
_HELLO_TIMEOUT = 10.0
_SESSION_ENV_KEYS = (
    "HERDR_PANE_ID",
    "HERDR_TERMINAL_ID",
    "HC_TERMINAL_ID",
    "CLAUDE_CODE_SESSION_ID",
    "TOWER_AGENT_SESSION",
    "TOWER_AGENT_MESSAGES_DB",
)


def socket_path():
    env = (os.environ.get("TOWER_MCP_SOCK") or "").strip()
    if env:
        return env
    return os.path.join(_REPO_ROOT, ".local", "tower-mcp.sock")


def lock_path(sock=None):
    return (sock or socket_path()) + ".lock"


def log_path():
    env = (os.environ.get("TOWER_MCP_DAEMON_LOG") or "").strip()
    if env:
        return env
    return os.path.join(_REPO_ROOT, ".local", "tower-mcp-daemon.log")


class _DaemonLog:
    def __init__(self, path):
        self.path = path
        self.run_id = uuid.uuid4().hex[:8]
        self._lock = threading.Lock()

    def write(self, step, detail=""):
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{ts} [{self.run_id}] {step}" + (f" {detail}" if detail else "") + "\n"
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                if os.path.exists(self.path) and os.path.getsize(self.path) > _MAX_LOG_BYTES:
                    try:
                        os.replace(self.path, self.path + ".1")
                    except OSError:
                        pass
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError:
                pass


def _clean_pane(value):
    if not isinstance(value, str):
        return None
    s = value.strip()
    return None if not s or _PLACEHOLDER.search(s) else s


def _clean_int(value):
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def build_session_server(hello):
    """按单个客户端首帧上下文构造隔离的 StdioMCP 实例。"""
    pane_id = _clean_pane(hello.get("pane_id"))
    parent_pid = _clean_int(hello.get("parent_pid"))
    claude_sid = hello.get("claude_sid")
    claude_sid = claude_sid.strip() if isinstance(claude_sid, str) else ""
    raw_session = hello.get("session")
    db = hello.get("db")
    db = db if isinstance(db, str) and db.strip() else None

    def pane():
        return pane_id or (host_pane_id(parent_pid) if parent_pid else None)

    def browser_pane():
        return (host_pane_id(parent_pid) if parent_pid else None) or pane_id

    transport = mcp_identity.transport()
    fixed = None
    if raw_session is not None:
        fixed = resolve_session(raw_session, transport, pane_id, parent_pid=parent_pid)

    def todo_sid():
        return fixed or mcp_identity.session_of(None, pane(), parent_pid, claude_sid=claude_sid)

    def goal_key():
        p = pane()
        try:
            sid = fixed or mcp_identity.session_of(None, p, parent_pid, claude_sid=claude_sid)
        except ValueError:
            sid = None
        return plugins.ask("task.mcp_key", p, sid, off=True)

    service = plugins.ask("mcp.service", fixed, db, None, pane, parent_pid,
                          default=None, off=True)
    if service is None:
        service = tower_mcp._CoreService(fixed)
    service.pane_fn = browser_pane
    return tower_mcp.create_server(service, todo_sid, goal_key, strict=False)


def _write_json(wfile, obj):
    try:
        wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        wfile.flush()
        return True
    except OSError:
        return False


class _SessionHandler(socketserver.StreamRequestHandler):
    def handle(self):
        dlog = self.server.dlog
        self.connection.settimeout(_HELLO_TIMEOUT)
        try:
            first = self.rfile.readline(65536)
        except OSError:
            return
        if not first:
            return
        try:
            hello = json.loads(first.decode("utf-8", "replace"))
        except ValueError:
            _write_json(self.wfile, {"_tower_err": "invalid hello json"})
            return
        if not isinstance(hello, dict) or hello.get("_tower_hello") != 1:
            _write_json(self.wfile, {"_tower_err": "missing _tower_hello"})
            return
        try:
            mcp_server = build_session_server(hello)
        except Exception as exc:  # noqa: BLE001
            dlog.write("hello_err", type(exc).__name__)
            _write_json(self.wfile, {"_tower_err": str(exc)})
            return
        if not _write_json(self.wfile, {"_tower_ok": 1, "pid": os.getpid()}):
            return
        self.connection.settimeout(None)
        self.server.track(1)
        try:
            while True:
                raw = self.rfile.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
                else:
                    resp = mcp_server.handle_message(msg)
                if resp is not None and not _write_json(self.wfile, resp):
                    break
        except OSError:
            pass
        finally:
            self.server.track(-1)


class MCPDaemonServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, sock_path, dlog):
        self.dlog = dlog
        self._active = 0
        self._active_lock = threading.Lock()
        self.want_exec = False
        os.makedirs(os.path.dirname(os.path.abspath(sock_path)), exist_ok=True)
        if os.path.exists(sock_path):
            try:
                os.unlink(sock_path)
            except OSError:
                pass
        super().__init__(sock_path, _SessionHandler)
        os.chmod(sock_path, 0o600)

    def track(self, delta):
        with self._active_lock:
            self._active += delta
            return self._active

    @property
    def active_connections(self):
        with self._active_lock:
            return self._active


def _daemon_self_test(modules, timeout=20):
    """用子进程跑一遍 tower_mcp 自检（握手 + 工具清单 + 导入已用模块），确保新代码可正常加载。"""
    import subprocess
    import tempfile
    from .mcp_refresh import BUSY, CHANGED, IMPORTS, REFRESHED, SELFTEST, _died

    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    payload = "".join(json.dumps(r) + "\n" for r in requests).encode()
    cmd = [sys.executable, "-c",
           f"import sys; sys.path.insert(0, {_REPO_ROOT!r}); from tower_app.tower_mcp import main; raise SystemExit(main())"]
    try:
        with tempfile.TemporaryDirectory() as scratch:
            done = subprocess.run(
                cmd, input=payload, capture_output=True, timeout=timeout,
                env={**os.environ, SELFTEST: scratch, IMPORTS: ",".join(modules),
                     REFRESHED: "selftest", "TOWER_MCP_DIRECT": "1"},
            )
    except subprocess.TimeoutExpired:
        return f"{timeout} 秒没跑完", True
    except OSError as error:
        return f"起不来 {type(error).__name__}", True
    if done.returncode:
        why = _died(done)
        return why, done.returncode < 0 or why.endswith(BUSY)
    try:
        said = [json.loads(line) for line in done.stdout.splitlines()]
        replies = {r["id"]: r["result"] for r in said if "id" in r}
        ok = CHANGED in said and replies[1]["serverInfo"] and replies[2]["tools"]
    except (ValueError, KeyError, TypeError):
        ok = False
    return "" if ok else "通知、握手应答或工具清单不对", False


def _refresh_loop(server, stop_event, dlog):
    """单点热更新检测：发现源码变更、过稳定期且自检通过后，优雅停服并交由主线程原地 exec。"""
    from .mcp_refresh import _sources

    refresh = SelfRefresh(lambda msg: dlog.write("refresh", msg))
    while not stop_event.wait(min(refresh._interval, 5.0)):
        refresh._track()
        if time.monotonic() < refresh._next:
            continue
        changed = refresh._changed()
        if not changed:
            refresh._next = time.monotonic() + refresh._interval
            continue
        wait = refresh._settle - refresh._age(changed)
        if wait > 0:
            refresh._next = time.monotonic() + min(wait, refresh._interval)
            continue
        version = (changed, _sources())
        if version == refresh._tried and time.monotonic() < refresh._again:
            refresh._next = time.monotonic() + refresh._interval
            continue
        dlog.write("refresh_detected", f"files={len(changed)}")
        why, busy = _daemon_self_test(refresh._used())
        if why:
            refresh._hold(version, "daemon", why, busy)
            refresh._next = time.monotonic() + refresh._interval
            continue
        if refresh._changed() != changed:
            refresh._next = time.monotonic() + refresh._settle
            continue
        dlog.write("refresh_restart", "selftest_ok")
        server.want_exec = True
        server.shutdown()
        return


def _acquire_lock(lpath):
    os.makedirs(os.path.dirname(os.path.abspath(lpath)), exist_ok=True)
    fd = os.open(lpath, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, f"{os.getpid()}\n".encode("ascii"))
    return fd


def _probe_alive(sock_path):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(sock_path)
            return True
    except OSError:
        return False


def _exec_argv(sock, no_refresh):
    """热更新重启命令行：显式注入仓库根到 sys.path 并保留 --sock/--no-refresh，不依赖 cwd。"""
    code = f"import sys; sys.path.insert(0, {_REPO_ROOT!r}); from tower_app.mcp_daemon import main; raise SystemExit(main())"
    cmd = [sys.executable, "-c", code, "--sock", sock]
    if no_refresh:
        cmd.append("--no-refresh")
    return cmd


def _strip_session_env():
    """剥离首个拉起会话可能带进来的会话级环境变量，防止守护进程串号。"""
    for key in _SESSION_ENV_KEYS:
        os.environ.pop(key, None)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tower 共享 MCP 后台服务")
    parser.add_argument("--sock", default=None, help="Unix socket 路径，默认 .local/tower-mcp.sock")
    parser.add_argument("--no-refresh", action="store_true", help="关闭自动热更新检测")
    args = parser.parse_args(argv)

    sock = args.sock or socket_path()
    lpath = lock_path(sock)
    dlog = _DaemonLog(log_path())
    _strip_session_env()

    lock_fd = _acquire_lock(lpath)
    if lock_fd is None:
        if _probe_alive(sock):
            return 0
        # 锁被占用但 socket 暂不可连，稍等确认后退出
        time.sleep(0.2)
        return 0

    server = None
    stop_event = threading.Event()
    try:
        # 预热核心与插件模块（所有连接共享这份内存）
        from .features.web.core import fail_log
        fail_log.watch("共享MCP服务")
        server = MCPDaemonServer(sock, dlog)
        dlog.write("started", f"pid={os.getpid()} sock={sock}")

        def _on_signal(signum, _frame):
            dlog.write("signal", f"sig={signum}")
            stop_event.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, _on_signal)
        signal.signal(signal.SIGINT, _on_signal)

        if not args.no_refresh and os.environ.get("TOWER_MCP_DAEMON_NO_REFRESH") != "1":
            threading.Thread(target=_refresh_loop, args=(server, stop_event, dlog), daemon=True).start()

        server.serve_forever(poll_interval=0.5)
    finally:
        stop_event.set()
        want_exec = bool(server and server.want_exec)
        if server is not None:
            server.server_close()
        try:
            if os.path.exists(sock):
                os.unlink(sock)
        except OSError:
            pass
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
        except OSError:
            pass
        dlog.write("stopped", f"exec={want_exec}")

    if want_exec:
        os.execv(sys.executable, _exec_argv(sock, args.no_refresh))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
