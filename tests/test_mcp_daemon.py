"""共享 Tower MCP 后台服务与极轻转发壳（Python + Go）测试。"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app import mcp_daemon, mcp_identity

REPO = Path(__file__).resolve().parents[1]
GO_PROXY = REPO / "bin" / "tower-mcp-proxy"


def _send_recv(sock, obj):
    sock.sendall((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    buf = bytearray()
    while b"\n" not in buf:
        chunk = sock.recv(65536)
        if not chunk:
            raise EOFError("socket closed")
        buf += chunk
    return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))


class IdentityParamTest(unittest.TestCase):
    def test_session_of_uses_explicit_claude_sid_and_parent_pid(self):
        # 即使守护进程环境里带着别人的 CLAUDE_CODE_SESSION_ID，显式传空串也不会泄漏
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "leaked-from-daemon"}), \
                patch.object(mcp_identity, "_parent_is_claude", return_value=True) as mock_is_claude, \
                patch.object(mcp_identity, "parent_session_id", return_value=None):
            got = mcp_identity.session_of(None, pane_id=None, parent_pid=4242, claude_sid="client-a-sid")
            self.assertEqual(got, "client-a-sid")
            mock_is_claude.assert_called_once_with(4242)

            with self.assertRaises(ValueError):
                mcp_identity.session_of(None, pane_id=None, parent_pid=4242, claude_sid="")

    def test_strip_session_env_and_exec_argv(self):
        with patch.dict(os.environ, {
            "HERDR_PANE_ID": "w1:p1",
            "CLAUDE_CODE_SESSION_ID": "dirty-sid",
            "TOWER_AGENT_SESSION": "dirty-agent",
            "TOWER_AGENT_MESSAGES_DB": "/tmp/dirty.db",
            "KEEP_ME": "1",
        }):
            mcp_daemon._strip_session_env()
            for key in ("HERDR_PANE_ID", "CLAUDE_CODE_SESSION_ID", "TOWER_AGENT_SESSION", "TOWER_AGENT_MESSAGES_DB"):
                self.assertNotIn(key, os.environ)
            self.assertEqual(os.environ.get("KEEP_ME"), "1")

        cmd = mcp_daemon._exec_argv("/tmp/x.sock", True)
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(cmd[1], "-c")
        self.assertIn(str(REPO), cmd[2])
        self.assertIn("--sock", cmd)
        self.assertIn("/tmp/x.sock", cmd)
        self.assertIn("--no-refresh", cmd)

    def test_browser_caller_isolated_per_connection_despite_dirty_daemon_env(self):
        from tower_plugins.browser import agent as browser_agent

        roster = [
            {"pane": "w1:p1", "session_id": "sid-a", "name": "A", "runtime": "claude"},
            {"pane": "w1:p2", "session_id": "sid-b", "name": "B", "runtime": "claude"},
            {"pane": "w9:p99", "session_id": "sid-dirty", "name": "D", "runtime": "claude"},
        ]

        class _FakeTransport:
            def roster(self):
                return roster

            def snapshot(self):
                return roster

        with patch.dict(os.environ, {"HERDR_PANE_ID": "w9:p99"}), \
                patch.object(mcp_daemon, "host_pane_id", return_value=None), \
                patch.object(mcp_identity, "transport", return_value=_FakeTransport()), \
                patch("tower_app.features.web.core.mirror_plugins.ask", return_value=None):
            srv_a = mcp_daemon.build_session_server({"pane_id": "w1:p1", "session": "sid-a", "claude_sid": ""})
            srv_b = mcp_daemon.build_session_server({"pane_id": "w1:p2", "session": "sid-b", "claude_sid": ""})

            # 通过各自构造的 service 调用 browser_agent._caller，绝不串到环境里的 w9:p99
            svc_a = mcp_daemon.tower_mcp._CoreService("sid-a")
            svc_a.transport = _FakeTransport()
            svc_a.pane_fn = lambda: "w1:p1"
            svc_b = mcp_daemon.tower_mcp._CoreService("sid-b")
            svc_b.transport = _FakeTransport()
            svc_b.pane_fn = lambda: "w1:p2"
            self.assertEqual(browser_agent._caller(svc_a), ("w1:p1", "sid-a"))
            self.assertEqual(browser_agent._caller(svc_b), ("w1:p2", "sid-b"))
            self.assertIsNotNone(srv_a)
            self.assertIsNotNone(srv_b)


class SharedDaemonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sock_path = str(self.tmp / "mcp.sock")
        self.log_path = str(self.tmp / "daemon.log")
        self.env_patch = patch.dict(os.environ, {
            "TOWER_TODOS_DIR": str(self.tmp / "todos"),
            "TOWER_GOALS_DIR": str(self.tmp / "goals"),
            "TOWER_TASKS_FILE": str(self.tmp / "none.json"),
            "TOWER_AGENT_MESSAGES_DB": str(self.tmp / "msg.sqlite3"),
            "TOWER_MCP_SOCK": self.sock_path,
            "TOWER_MCP_DAEMON_LOG": self.log_path,
        })
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def _start_inproc_daemon(self):
        dlog = mcp_daemon._DaemonLog(self.log_path)
        srv = mcp_daemon.MCPDaemonServer(self.sock_path, dlog)
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            t.join(timeout=3)

        self.addCleanup(stop)
        return srv

    def test_two_sessions_isolated_on_same_daemon(self):
        self._start_inproc_daemon()
        self.assertEqual(os.stat(self.sock_path).st_mode & 0o777, 0o600)

        s1 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s2 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(s1.close)
        self.addCleanup(s2.close)
        s1.connect(self.sock_path)
        s2.connect(self.sock_path)

        r1 = _send_recv(s1, {"_tower_hello": 1, "session": "sid-alpha", "claude_sid": "", "db": str(self.tmp / "msg.sqlite3")})
        r2 = _send_recv(s2, {"_tower_hello": 1, "session": "sid-beta", "claude_sid": "", "db": str(self.tmp / "msg.sqlite3")})
        self.assertEqual(r1["_tower_ok"], 1)
        self.assertEqual(r2["_tower_ok"], 1)
        self.assertEqual(r1["pid"], r2["pid"])

        # 两个会话各自写 todo，互不串号
        _send_recv(s1, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "todo_write", "arguments": {"todos": [{"content": "alpha-task", "status": "pending"}]}}})
        _send_recv(s2, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "todo_write", "arguments": {"todos": [{"content": "beta-task", "status": "pending"}]}}})

        got1 = json.loads(_send_recv(s1, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                          "params": {"name": "todo_read", "arguments": {}}})["result"]["content"][0]["text"])
        got2 = json.loads(_send_recv(s2, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                          "params": {"name": "todo_read", "arguments": {}}})["result"]["content"][0]["text"])
        self.assertEqual(got1["session"], "sid-alpha")
        self.assertEqual(got1["todos"][0]["content"], "alpha-task")
        self.assertEqual(got2["session"], "sid-beta")
        self.assertEqual(got2["todos"][0]["content"], "beta-task")

    def test_slow_call_does_not_block_other_client(self):
        self._start_inproc_daemon()
        gate = threading.Event()
        entered = threading.Event()
        orig_build = mcp_daemon.build_session_server

        def build_with_slow(hello):
            server = orig_build(hello)

            @server.tool(name="slow_test_tool")
            def slow_test_tool():
                entered.set()
                gate.wait(timeout=5)
                return "done"

            return server

        with patch.object(mcp_daemon, "build_session_server", side_effect=build_with_slow):
            s1 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s2 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(s1.close)
            self.addCleanup(s2.close)
            s1.connect(self.sock_path)
            s2.connect(self.sock_path)
            _send_recv(s1, {"_tower_hello": 1, "session": "sid-1", "claude_sid": ""})
            _send_recv(s2, {"_tower_hello": 1, "session": "sid-2", "claude_sid": ""})

            res1 = {}

            def run_slow():
                res1["r"] = _send_recv(s1, {"jsonrpc": "2.0", "id": 10, "method": "tools/call",
                                            "params": {"name": "slow_test_tool", "arguments": {}}})

            th = threading.Thread(target=run_slow)
            th.start()
            self.assertTrue(entered.wait(timeout=3))
            # s1 阻塞期间，s2 立刻拿到 ping 响应
            t0 = time.monotonic()
            pong = _send_recv(s2, {"jsonrpc": "2.0", "id": 11, "method": "ping"})
            self.assertEqual(pong["id"], 11)
            self.assertLess(time.monotonic() - t0, 1.0)
            gate.set()
            th.join(timeout=3)
            self.assertEqual(res1["r"]["result"]["content"][0]["text"], "done")


class ProxyIntegrationTest(unittest.TestCase):
    def _run_proxy_roundtrip(self, cmd_builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sock = str(tmp / "t.sock")
            env = {
                **os.environ,
                "TOWER_MCP_SOCK": sock,
                "TOWER_MCP_DAEMON_LOG": str(tmp / "d.log"),
                "TOWER_MCP_DAEMON_NO_REFRESH": "1",
                "TOWER_TODOS_DIR": str(tmp / "todos"),
                "TOWER_GOALS_DIR": str(tmp / "goals"),
                "TOWER_TASKS_FILE": str(tmp / "none.json"),
                "TOWER_AGENT_MESSAGES_DB": str(tmp / "m.sqlite3"),
            }
            env.pop("TOWER_MCP_DIRECT", None)
            env.pop("TOWER_MCP_SELFTEST", None)
            env.pop("HERDR_PANE_ID", None)

            proc = subprocess.Popen(
                cmd_builder(sock, str(tmp / "m.sqlite3")),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=env, cwd=REPO,
            )
            try:
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
                proc.stdin.flush()
                r1 = json.loads(proc.stdout.readline())
                r2 = json.loads(proc.stdout.readline())
                self.assertEqual(r1["result"]["serverInfo"]["name"], "tower")
                tools = {t["name"] for t in r2["result"]["tools"]}
                self.assertTrue({"todo_write", "task_add", "send_message"} <= tools)

                # 杀掉守护进程模拟重启，验证转发壳自动重连并补发 list_changed
                lock_pid = int(Path(sock + ".lock").read_text().strip())
                os.kill(lock_pid, signal.SIGTERM)
                # 等待旧守护退出，然后发下一个请求，期望收到 list_changed 和新响应
                time.sleep(0.4)
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}) + "\n")
                proc.stdin.flush()
                got_notice = False
                got_pong = False
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and not (got_notice and got_pong):
                    line = proc.stdout.readline()
                    if not line:
                        break
                    msg = json.loads(line)
                    if msg.get("method") == "notifications/tools/list_changed":
                        got_notice = True
                    elif msg.get("id") == 3:
                        got_pong = True
                self.assertTrue(got_notice, "重连后未收到 notifications/tools/list_changed")
                self.assertTrue(got_pong, "重连后未收到 ping 响应")
            finally:
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    try:
                        stream.close()
                    except OSError:
                        pass
                proc.wait(timeout=5)
                if Path(sock + ".lock").exists():
                    try:
                        os.kill(int(Path(sock + ".lock").read_text().strip()), signal.SIGTERM)
                    except (OSError, ValueError):
                        pass

    def test_python_proxy_autostart_and_reconnect(self):
        self._run_proxy_roundtrip(
            lambda sock, db: [sys.executable, "-m", "tower_app.mcp_proxy",
                              "--sock", sock, "--session", "sid-py", "--db", db]
        )

    @unittest.skipUnless(GO_PROXY.exists(), "bin/tower-mcp-proxy 未编译")
    def test_go_proxy_autostart_and_reconnect(self):
        self._run_proxy_roundtrip(
            lambda sock, db: [str(GO_PROXY), "--repo", str(REPO), "--python", sys.executable,
                              "--sock", sock, "--session", "sid-go", "--db", db]
        )


if __name__ == "__main__":
    unittest.main()
