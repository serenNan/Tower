"""bridge_socket.py — 会话里的命令行入口与 8792 服务之间的本机通道：Unix socket，权限 0600，一次连接一问一答（各一行 JSON）。
路径取 TOWER_BRIDGE_SOCK，默认 <主仓库>/.local/share-bridge.sock；预览副本不监听。"""
import errno
import json
import os
import socket
import socketserver
import threading
import time

from tower_app.mcp_identity import host_pane_id

from . import bridge_api, store

MAX_REQ = 16384


def sock_path():
    return os.environ.get("TOWER_BRIDGE_SOCK") or str(store.main_root() / ".local" / "share-bridge.sock")


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def caller_pane(conn):
    """从调用进程往上找到宿主 Agent，读它启动时的 pane 号；不信请求里自报的值，改环境变量冒充不了别的会话。"""
    try:
        pid = conn.getsockopt(0, 2)  # macOS：SOL_LOCAL=0，LOCAL_PEERPID=2
    except OSError:
        return None
    return host_pane_id(pid)


def _in_use(path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        try:
            s.connect(path)
            return True
        except (ConnectionRefusedError, FileNotFoundError):
            return False
        except OSError as e:
            return not os.path.exists(path) or e.errno != errno.ENOTSOCK  # 残留的普通文件可以清掉


def serve(*, sess):
    """开始监听并返回 server；已有实例在听返回 None。残留的 socket 文件会清掉。"""
    path = sock_path()
    if os.path.lexists(path):
        if _in_use(path):
            return None
        os.unlink(path)

    class Handler(socketserver.StreamRequestHandler):
        timeout = 10

        def handle(self):
            try:
                req = json.loads(self.rfile.readline(MAX_REQ))
                pane = caller_pane(self.connection)
                out = (bridge_api.agent_request({**req, "pane": pane}, sess=sess) if pane and isinstance(req, dict)
                       else {"ok": False, "error": "认不出调用的会话，请在 Tower 会话里直接运行"})
            except (ValueError, OSError):
                out = {"ok": False, "error": "请求无效"}
            except Exception as e:  # noqa: BLE001 出错要让调用方看到，不能只断开
                print(f"[share-bridge] 处理请求失败: {type(e).__name__}: {e}", flush=True)
                out = {"ok": False, "error": "Tower 内部错误"}
            try:
                self.wfile.write(json.dumps(out, ensure_ascii=False).encode() + b"\n")
            except OSError:
                pass

    srv = _Server(path, Handler)
    os.chmod(path, 0o600)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


_mu = threading.Lock()
_srv = None
_stop_ev = threading.Event()


def start(sess=None):
    """服务启动或插件打开时调用：旧进程还没退干净时每 5 秒重试，直到接手；重复调用无副作用。"""
    with _mu:
        if _srv is not None:
            return
        _stop_ev.clear()
    if sess is None:
        import tower_app.features.web.chat.mirror_sessions as sess

    def run():
        global _srv
        while not _stop_ev.is_set():
            try:
                srv = serve(sess=sess)
                if srv:
                    with _mu:
                        if _stop_ev.is_set():
                            srv.shutdown()
                            srv.server_close()
                            return
                        _srv = srv
                    print("[share-bridge] 本机通道已就绪", flush=True)
                    return
            except OSError as e:
                print(f"[share-bridge] 本机通道启动失败，5 秒后重试: {e}", flush=True)
            _stop_ev.wait(5)
    threading.Thread(target=run, daemon=True).start()


def stop():
    """插件关闭时调用：停掉监听并清理 socket 文件；重复调用无副作用。"""
    global _srv
    with _mu:
        _stop_ev.set()
        srv, _srv = _srv, None
    if srv is not None:
        try:
            srv.shutdown()
            srv.server_close()
        except OSError:
            pass
        try:
            os.unlink(sock_path())
        except OSError:
            pass


def call(req, timeout=45):
    """命令行侧：发一个请求 -> 回包字典；连不上抛 OSError。"""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(sock_path())
        s.sendall(json.dumps(req, ensure_ascii=False).encode() + b"\n")
        with s.makefile("rb") as f:
            return json.loads(f.readline() or b"{}")
