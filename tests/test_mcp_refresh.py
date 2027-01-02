"""工具程序自动换新（tower_app/mcp_refresh.py）：真子进程里改代码，看换不换、请求丢不丢、身份认不认得。"""
import importlib.util
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from tests.mcp_refresh_harness import CHANGED, EXTRA, PYTHON, REPO, Copy, Server, add_probe, base_env, command
from tower_app.mcp_refresh import RETRY, SelfRefresh, self_test

SDK = importlib.util.find_spec("mcp") is not None
SETTLED = 1.5  # 稳定期 0.5 秒 + 检查间隔 0.2 秒，再留余量


class DemoTest(unittest.TestCase):
    def setUp(self):
        self.copy = Copy(self)
        self.env = {**base_env(self.copy.tmp), "DEMO_DIR": str(self.copy.tmp)}
        self.server = Server(command(self.copy.tmp, "demo"), self.env)
        self.addCleanup(self.server.close)
        self.hello = self.server.ask("initialize", {"protocolVersion": "2025-03-26"})

    def add_tool(self):
        self.copy.edit("demo.py", "# EXTRA", EXTRA)

    def assert_refreshed(self):
        self.assertEqual(self.server.recv().get("method"), CHANGED)
        self.assertIn("added", self.server.names())

    def test_idle_refresh_keeps_pid_and_notifies(self):
        self.assertEqual(self.hello["capabilities"], {"tools": {"listChanged": True}})
        self.assertNotIn("added", self.server.names())
        self.add_tool()
        self.assert_refreshed()
        got = self.server.tool("echo")
        self.assertEqual(got["pid"], self.server.proc.pid)
        self.assertIsNone(got["marker"])  # 标记用完就清，不传给再起的子进程
        self.copy.wait_for("log", "已换新到版本")
        self.assertEqual(len([x for x in self.copy.lines("log") if "已换新" in x]), 1)  # 自检那份不许也说换了
        self.assertEqual(len(self.copy.lines("selftests")), 1)

    def test_requests_during_change_each_answered_once_in_order(self):
        sent, seen = [], threading.Event()

        def send():
            args = {"text": str(len(sent)), "sleep": 0.01}
            sent.append(self.server.send("tools/call", {"name": "echo", "arguments": args}))

        def flood():  # 一直发到看见换新通知，再补几条打到新进程上；慢机器也能保证「换新发生在请求流中途」
            while not seen.is_set() and len(sent) < 2000:
                for _ in range(4):
                    send()
                if len(sent) == 12:
                    self.add_tool()
                time.sleep(0.1)
            for _ in range(8):
                send()

        thread = threading.Thread(target=flood)
        thread.start()
        got, notices = [], 0
        while thread.is_alive() or len(got) < len(sent):
            try:
                reply = self.server.recv(timeout=0.5)
            except queue.Empty:
                self.assertIsNone(self.server.proc.poll())
                continue
            if reply.get("method") == CHANGED:
                notices += 1
                seen.set()
            else:
                got.append((reply["id"], json.loads(reply["result"]["content"][0]["text"])["text"]))
        self.assertEqual(got, [(req, str(i)) for i, req in enumerate(sent)])
        self.assertEqual(notices, 1)
        self.assertLess(len(sent), 2000, "请求流里一直没换新")
        self.assertIn("added", self.server.names())

    def test_broken_code_keeps_old_and_is_tried_once(self):
        good = (self.copy.package / "demo.py").read_text(encoding="utf-8")
        self.copy.edit("demo.py", "def main():", "def main(:")
        self.copy.wait_for("log", "自检没过")
        time.sleep(SETTLED)
        self.assertNotIn("added", self.server.names())
        self.assertEqual(len([x for x in self.copy.lines("log") if "自检没过" in x]), 1)
        self.assertTrue(self.server.replies.empty())
        (self.copy.package / "demo.py").write_text(good.replace("# EXTRA", EXTRA), encoding="utf-8")
        self.assert_refreshed()

    def test_fixing_only_the_newly_added_module_is_noticed(self):
        """坏的是新添的文件：修它的时候，加载过的一个都没变，也得再试。"""
        fresh = self.copy.package / "fresh.py"
        fresh.write_text("VALUE = (", encoding="utf-8")
        self.copy.edit("demo.py", "from tower_app.mcp_stdio", "from tower_app import fresh\nfrom tower_app.mcp_stdio")
        self.copy.wait_for("log", "自检没过（退出码 1 SyntaxError）")
        time.sleep(SETTLED)
        self.assertEqual(len(self.copy.lines("log")), 1, "没人动过就不再试")
        fresh.write_text("VALUE = 1", encoding="utf-8")
        self.assertEqual(self.server.recv().get("method"), CHANGED)

    def test_new_code_that_dies_right_after_refresh_is_rejected(self):
        self.copy.edit("mcp_refresh.py", "        return CHANGED\n", "        return CHANGED['x']\n")
        self.copy.wait_for("log", "自检没过（退出码 1 KeyError）")
        self.assertIn("echo", self.server.names())

    def test_new_code_that_lists_no_tools_is_rejected(self):
        self.copy.edit("demo.py", "server.run(refresh=refresh)", "server._tools.clear()\n    server.run(refresh=refresh)")
        self.copy.wait_for("log", "自检没过")
        self.assertIn("echo", self.server.names())

    def test_half_a_request_delays_refresh_and_split_characters_survive(self):
        line = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                           "params": {"name": "echo", "arguments": {"text": "中文内容"}}}, ensure_ascii=False).encode()
        cut = line.index("中".encode()) + 1  # 切在一个汉字的字节中间
        self.server.write(line[:cut])
        self.add_tool()
        time.sleep(SETTLED)
        self.assertTrue(self.server.replies.empty())
        self.assertEqual(self.copy.lines("selftests"), [])
        self.server.write(line[cut:] + b"\n")
        self.assertEqual(json.loads(self.server.recv()["result"]["content"][0]["text"])["text"], "中文内容")
        self.assert_refreshed()

    def test_last_line_without_newline_is_answered_at_eof(self):
        self.server.write(b'{"jsonrpc":"2.0","id":8,"method":"ping"}\n{"jsonrpc":"2.0","id":9,"method":"ping"}')
        self.server.proc.stdin.close()
        self.assertEqual([self.server.recv()["id"], self.server.recv()["id"]], [8, 9])
        self.assertEqual(self.server.proc.wait(timeout=10), 0)

    def test_deleted_module_does_not_block_refresh_forever(self):
        (self.copy.package / "helper.py").write_text("", encoding="utf-8")
        self.copy.edit("demo.py", "from tower_app.mcp_stdio", "from tower_app import helper\nfrom tower_app.mcp_stdio")
        self.assertEqual(self.server.recv().get("method"), CHANGED)
        self.copy.edit("demo.py", "from tower_app import helper\n", "")
        (self.copy.package / "helper.py").unlink()
        self.assertEqual(self.server.recv().get("method"), CHANGED)

    def load_lazy(self):
        self.assertEqual(self.server.tool("lazy"), {"value": "old"})
        self.server.ask("ping")  # 回了这一条，说明上一条之后的空闲记账已经做过

    def test_broken_lazily_imported_module_keeps_old(self):
        self.load_lazy()
        self.copy.edit("later.py", 'VALUE = "old"', "VALUE = (")
        self.copy.wait_for("log", "自检没过")
        self.assertEqual(self.server.tool("lazy"), {"value": "old"})
        self.assertTrue(self.server.replies.empty())

    def test_deleted_lazily_imported_module_does_not_block_refresh(self):
        self.load_lazy()
        self.copy.edit("demo.py", "from tower_app import later  # 用到才导入的模块\n        return {\"value\": later.VALUE}",
                       "return {\"value\": \"gone\"}")
        (self.copy.package / "later.py").unlink()
        self.assertEqual(self.server.recv().get("method"), CHANGED)
        self.assertEqual(self.server.tool("lazy"), {"value": "gone"})

    def test_lazy_import_cycle_is_not_mistaken_for_broken_code(self):
        # 只有先导 cyc_a 才导得通；而 sys.modules 里先导完的 cyc_b 排在前面
        (self.copy.package / "cyc_a.py").write_text("A = 1\nfrom tower_app import cyc_b\nX = cyc_b.Y\n", encoding="utf-8")
        (self.copy.package / "cyc_b.py").write_text("from tower_app.cyc_a import A\nY = A\n", encoding="utf-8")
        self.copy.edit("later.py", "VALUE", "from tower_app import cyc_a\nVALUE")
        self.load_lazy()
        self.add_tool()
        self.assert_refreshed()


class GuardTest(unittest.TestCase):
    """换新是顺手活：它自己出什么错都不能带倒服务。"""

    def test_check_blowing_up_never_stops_requests(self):
        logged = []
        with patch.dict(os.environ, {"TOWER_MCP_REFRESH_INTERVAL": "0"}):
            refresh = SelfRefresh(logged.append)
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        os.write(write, b"a\nb\n")
        os.close(write)
        with patch.object(refresh, "_check", side_effect=RuntimeError("boom")):
            self.assertEqual(list(refresh.lines(read)), ["a", "b"])
        self.assertEqual(logged, ["换新检查出错（RuntimeError），继续用旧代码"])  # 一直出错也只记一次

    def test_when_the_same_version_is_tried_again(self):
        logged, now, sources = [], [0.0], ["甲"]
        busy, broken = ("20 秒没跑完", True), ("退出码 1", False)
        refresh = SelfRefresh(logged.append)
        with patch.object(refresh, "_changed", return_value={"x": (1, 1)}), \
                patch("tower_app.mcp_refresh._sources", lambda: sources[0]), \
                patch("tower_app.mcp_refresh.time.monotonic", lambda: now[0]), \
                patch("tower_app.mcp_refresh.self_test", side_effect=[busy] * 5 + [broken, busy]) as tested:
            def at(moment, source, tries, words=""):
                logged.clear()
                now[0], sources[0] = moment, source
                refresh._check()
                self.assertEqual((tested.call_count, len(logged)), (tries, bool(words)), (moment, source, logged))
                self.assertIn(words, "".join(logged))

            at(0, "甲", 1, "多半是机器忙")
            at(60, "甲", 1)  # 忙的过十分钟再试，只记一次
            at(RETRY, "甲", 2)
            at(RETRY + 60, "乙", 3, "多半是机器忙")  # 源码又改了：马上试，次数重数
            at(RETRY * 3, "乙", 4)
            at(RETRY * 5, "乙", 5, "自检没过")  # 连着三次都没验成，也当它坏
            at(RETRY * 99, "乙", 5)
            at(RETRY * 99, "丙", 6, "自检没过")  # 坏的一次就停手
            at(RETRY * 999, "丙", 6)
            at(RETRY * 999, "丁", 7, "多半是机器忙")

    def test_failing_to_switch_keeps_the_old_one(self):
        logged = []
        refresh = SelfRefresh(logged.append)
        with patch.object(refresh, "_changed", return_value={"x": (1, 1)}), \
                patch("tower_app.mcp_refresh._sources", return_value="甲"), \
                patch("tower_app.mcp_refresh.self_test", return_value=("", False)), \
                patch("tower_app.mcp_refresh.os.execv", side_effect=OSError(12, "no memory")) as switch:
            refresh._check()
            refresh._check()
        self.assertEqual((switch.call_count, len(logged)), (1, 1), logged)
        self.assertIn("换新失败（OSError）", logged[0])
        self.assertNotIn("TOWER_MCP_REFRESHED", os.environ)

    def test_only_a_bad_exit_means_broken_code(self):
        for code, timeout, busy in (("import time; time.sleep(9)", 0.2, True), ("raise KeyError('机密')", 20, False),
                                    (f"import os; os.kill(os.getpid(), {signal.SIGKILL:d})", 20, True),
                                    ("import subprocess; raise subprocess.TimeoutExpired('git', 5)", 20, True)):
            with self.subTest(code=code), patch("tower_app.mcp_refresh._command", return_value=[sys.executable, "-c", code]):
                why, was_busy = self_test([], timeout=timeout)
                self.assertTrue(why)
                self.assertEqual(was_busy, busy, why)
                self.assertNotIn("机密", why)
        with patch("tempfile.TemporaryDirectory", side_effect=OSError(28, "full")):
            self.assertEqual(self_test([]), ("起不来 OSError", True))


class TowerEntryTest(unittest.TestCase):
    """真正的三合一入口，挂在冒充的 claude 宿主下面；pane 号只能沿父进程链从宿主那里认。"""

    def setUp(self):
        self.copy = Copy(self, full=True)
        tmp = self.copy.tmp
        self.env = {**base_env(tmp), "TOWER_LOG_DIR": str(tmp), "TOWER_AGENT_MESSAGES_DB": str(tmp / "m.sqlite3"),
                    "TOWER_TODOS_DIR": str(tmp / "todos"), "TOWER_GOALS_DIR": str(tmp / "goals"),
                    "TOWER_TASKS_FILE": str(tmp / "tasks.json")}
        (tmp / "tasks.json").write_text(json.dumps({"tasks": [
            {"id": 1, "created": "2026-01-01", "state": "open", "pane": "w9:p9"}]}), encoding="utf-8")

    def host(self):
        """宿主带着 HERDR_PANE_ID，但起工具程序时剥掉它（codex 等就是这么干的）。"""
        code = ("import json, os, subprocess; env = dict(os.environ); env.pop('HERDR_PANE_ID'); "
                "raise SystemExit(subprocess.call(json.loads(os.environ['HOST_CMD']), env=env))")
        env = {**self.env, "HERDR_PANE_ID": "w9:p9",
               "HOST_CMD": json.dumps(command(self.copy.tmp, "tower_mcp"))}
        server = Server(["claude", "-c", code], env, executable=PYTHON)
        self.addCleanup(server.close)
        return server

    def test_refresh_keeps_identity_and_pid(self):
        server = self.host()
        server.ask("initialize", {"protocolVersion": "2025-03-26"})
        self.assertNotIn("probe_pid", server.names())
        self.assertEqual(server.ask("tools/call", {"name": "task_add", "arguments": {"title": "前"}})["isError"], False)
        add_probe(self.copy.package)
        self.assertEqual(server.recv(timeout=40).get("method"), CHANGED)
        self.assertIn("probe_pid", server.names())
        self.assertFalse(server.ask("tools/call", {"name": "task_add", "arguments": {"title": "后"}})["isError"])
        goals = [g["title"] for g in server.tool("task_read")["goals"]]
        self.assertEqual(goals, ["前", "后"])
        self.assertEqual([p.name for p in (self.copy.tmp / "goals").glob("*.json")], ["line-1-2026-01-01.json"])
        self.copy.wait_for("failures.log", "已换新到版本")

    def test_selftest_walks_the_real_startup(self):
        """真启动会走的路自检都要走到：漏一条，坏代码就会让几十个会话同时断掉。"""
        server = self.host()
        server.ask("initialize")
        store, table = "../tower_plugins/messages/store.py", "registered INTEGER NOT NULL DEFAULT 0);"
        cases = [("../tower_plugins/live_progress/todo_writer_mode.py", "def writer_of(session_id=None):", "def writer_of(session_id=None):\n    raise KeyError"),
                 (store, "def database_path():", "def database_path():\n    raise KeyError"),
                 # 只在新建的库上才跑得通，碰到已有的老表就报错
                 (store, table, table[:-2] + ", nick TEXT); CREATE INDEX IF NOT EXISTS agents_nick ON agents(nick);")]
        for count, (name, old, new) in enumerate(cases, 1):
            with self.subTest(new=new):
                good = (self.copy.package / name).read_text(encoding="utf-8")
                self.copy.edit(name, old, new)
                end = time.monotonic() + 40
                while len(said := [x for x in self.copy.lines("failures.log") if "自检没过" in x]) < count and time.monotonic() < end:
                    time.sleep(0.05)
                self.assertEqual(len(said), count, said)
                self.assertIn("task_add", server.names())
                (self.copy.package / name).write_text(good, encoding="utf-8")
                self.assertEqual(server.recv(timeout=40).get("method"), CHANGED)

    def test_selftest_leaves_real_message_db_alone(self):
        (self.copy.tmp / "s").mkdir()
        server = Server(command(self.copy.tmp, "tower_mcp"), {**self.env, "TOWER_MCP_SELFTEST": str(self.copy.tmp / "s")})
        self.addCleanup(server.close)
        server.ask("initialize")
        self.assertIn("send_message", server.names())
        self.assertFalse((self.copy.tmp / "m.sqlite3").exists())
        self.assertTrue((self.copy.tmp / "s" / "m.sqlite3").exists())

    @unittest.skipUnless(SDK, "可选 MCP SDK 未安装")
    def test_official_client_sees_notification_and_new_tool(self):
        # 单开进程：官方库一导入就会改掉本进程里 ToolError 的取法，连累别的用例
        done = subprocess.run([sys.executable, "-m", "tests.mcp_refresh_harness", str(self.copy.tmp), json.dumps(self.env)],
                              cwd=REPO, capture_output=True, text=True, timeout=90)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
