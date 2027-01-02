"""用完没人关的模拟器和预览：闲够半小时才关，在用、停放、不该碰的一律不动。"""
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import tower_app.features.web.core.mirror_idle_sweep as sweep

UID = os.getuid()
DEV = "66FEF497-D366-4954-AF6E-E7D976EB5F9F"
MIN = 60


class Fake:
    """假的 ps / lsof / simctl：按命令给输出，记下真正动手的命令。"""

    def __init__(self):
        self.rows, self.listen, self.linked, self.env, self.cwd = [], {}, [], {}, {}
        self.calls, self.rc, self.session = [], 0, {}

    def __call__(self, cmd, **_):
        out = ""
        if cmd[:2] == ["ps", "-axo"]:
            out = "\n".join(f"{pid:>5} {ppid:>5} {UID} {age} {text}" for pid, ppid, age, text in self.rows)
        elif cmd[0] == "ps":
            out = "\n".join(f"{p} python x SECRET=1 CLAUDE_CODE_SESSION_ID={self.session.get(int(p), 'sid-old')} HERDR_PANE_ID={self.env[int(p)]} HOME=/x"
                            for p in cmd[-1].split(",") if int(p) in self.env)
        elif cmd[0] == "lsof" and "cwd" in cmd:
            out = "\n".join(f"p{p}\nfcwd\nn{self.cwd[int(p)]}" for p in cmd[3].split(",") if int(p) in self.cwd)
        elif cmd[0] == "lsof":
            out = "\n".join(f"p{p}\nf3\nn127.0.0.1:{port}\nTST=LISTEN\nTQR=0" for p, port in self.listen.items())
            out += "".join(f"\np{p}\nf4\nn127.0.0.1:{a}->127.0.0.1:{b}\nTST=ESTABLISHED" for p, a, b in self.linked)
        else:
            self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, self.rc, out, "boom" if self.rc else "")


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home, self.fake, self.now, self.killed = Path(temp.name), Fake(), 1_000_000.0, []
        self.count, self.rate = {}, {}  # 每个进程的系统调用次数、每秒涨几次
        self.panes, self.parked, self.asked = [("w1:pA", "sid-a", "/Users/x/repo", None), ("w1:pB", "sid-b", None, None)], set(), []
        self.make()

    def make(self):
        self.sweep = sweep.Sweep(lambda: self.panes, lambda: self.parked, self.home, run=self.fake, clock=lambda: self.now,
                                 kill=lambda pid, sig: self.killed.append((pid, sig)), sim_log=self.home / "sim.log", own=lambda: self.asked,
                                 awake=lambda: self.now, calls=self.count.get)

    def go(self, minutes=0):
        self.now += minutes * MIN
        for pid, rate in self.rate.items():
            self.count[pid] = self.count.get(pid, 0) + round(rate * minutes * MIN)
        self.sweep.step()

    def log(self):
        path = self.home / "idle-sweep.log"
        return path.read_text() if path.exists() else ""


class ParseTests(unittest.TestCase):
    def test_etime(self):
        for text, want in (("05:07", 307), ("01:00:02", 3602), ("16-01:00:00", 16 * 86400 + 3600)):
            self.assertEqual(sweep.seconds(text), want)


class SimulatorTests(Base):
    def setUp(self):
        super().setUp()
        self.root = self.home / "Devices" / DEV
        self.apps = self.root / "data/Containers/Bundle/Application"
        self.apps.mkdir(parents=True)
        self.touch(self.apps, 600)
        self.boot("10:00:00")

    def touch(self, path, minutes_ago):
        at = self.now - minutes_ago * MIN
        os.utime(path, (at, at))

    def boot(self, age, *more):
        self.fake.rows = [(500, 1, age, f"launchd_sim {self.root}/data/var/run/launchd_bootstrap.plist"), *more]

    def off(self):
        return [c for c in self.fake.calls if "shutdown" in c]

    def test_idle_half_hour_shuts_only_that_device(self):
        self.go()
        self.assertEqual(self.off(), [["xcrun", "simctl", "shutdown", DEV]])
        self.assertIn("rc=0", self.log())

    def test_failure_is_logged_with_reason(self):
        self.fake.rc = 3
        self.go()
        self.assertIn("rc=3 err=boom", self.log())

    def test_just_booted_or_installed_or_opened_app_stays(self):
        self.boot("05:00")
        self.go()
        self.boot("10:00:00")
        new = self.apps / "NEW"
        new.mkdir()
        self.touch(new, 10)
        self.touch(self.apps, 600)
        self.go()
        self.touch(new, 600)
        self.boot("10:00:00", (501, 500, "08:00", f"{self.apps}/NEW/Isle.app/Isle"))
        self.go()
        self.assertEqual(self.off(), [])

    def test_widget_restarted_by_system_does_not_count(self):
        self.boot("10:00:00", (501, 500, "08:00", f"{self.apps}/A/Isle.app/PlugIns/Ext.appex/Ext"))
        self.go()
        self.assertEqual(len(self.off()), 1)

    def test_running_test_or_open_window_resets_the_clock(self):
        for cmd in ("/Applications/Xcode.app/Contents/Developer/usr/bin/xcodebuild test -scheme A",
                    "/Applications/Xcode.app/Contents/Developer/usr/bin/simctl io booted recordVideo a.mp4",
                    "/Applications/Xcode.app/Contents/Developer/Applications/Simulator.app/Contents/MacOS/Simulator"):
            with self.subTest(cmd=cmd):
                self.fake.calls.clear()
                self.boot("10:00:00", (900, 1, "00:05", cmd))
                self.go()
                self.boot("10:00:00")
                self.go(29)
                self.assertEqual(self.off(), [])
                self.go(1)
                self.assertEqual(len(self.off()), 1)

    def command(self, minutes_ago, tool="CoreSimulator.simctl"):
        at = time.localtime(self.now - minutes_ago * MIN)
        with (self.home / "sim.log").open("a") as f:
            f.write(f"{time.strftime('%b %d %H:%M:%S', at)} Mac com.apple.{tool}[123] <Notice>: Connecting\n")

    def test_short_commands_seen_in_the_simulator_log_count_as_use(self):
        for tool in ("CoreSimulator.simctl", "dt.xcodebuild"):
            with self.subTest(tool):
                (self.home / "sim.log").write_text("")
                self.command(29, tool)
                self.go()
                self.assertEqual(self.off(), [])
        self.go(5)
        self.assertEqual(len(self.off()), 1)

    def test_log_has_no_year_so_new_year_eve_still_counts(self):
        self.now = time.mktime((2027, 1, 1, 0, 10, 0, 0, 0, -1))
        self.touch(self.apps, 600)
        self.command(15)
        self.go()
        self.assertEqual(self.off(), [])

    def test_our_own_lookups_do_not_count(self):
        self.command(10)
        self.asked = [self.now - 10 * MIN + 2]
        self.go()
        self.assertEqual(len(self.off()), 1)

    def test_nothing_booted_runs_no_command(self):
        self.fake.rows = [(9, 1, "10:00", "python x.py")]
        self.go()
        self.assertEqual(self.fake.calls, [])


class PreviewTests(Base):
    def setUp(self):
        super().setUp()
        self.fake.rows = [(700, 1, "10:00:00", "/opt/homebrew/bin/python3 webapp/run.py --key=TOPSECRET")]
        self.fake.listen, self.fake.env = {700: 8115}, {700: "w1:pB"}
        self.fake.cwd = {700: "/Users/x/repo/.claude/worktrees/a"}
        self.go()  # 看见 pB 开着

    def close_b(self):
        self.panes = self.panes[:1]

    def test_closed_line_preview_stops_after_half_hour_quiet(self):
        self.go(60)
        self.close_b()
        self.go()
        self.go(29)
        self.assertEqual(self.killed, [])
        self.go(1)
        self.assertEqual(self.killed, [(700, signal.SIGTERM)])
        self.assertIn("端口 8115", self.log())
        self.assertNotIn("SECRET", self.log())

    def test_children_go_too_and_child_port_counts(self):
        for title in ("node /Users/x/repo/.claude/worktrees/a/node_modules/.bin/vite", "next-server (v15.1.0)"):  # npm 隔着一层 sh；有的框架会改进程名
            with self.subTest(title):
                self.killed.clear()
                self.fake.rows = [(700, 1, "10:00", "npm run dev"), (701, 700, "10:00", "sh -c next dev"), (702, 701, "10:00", title)]
                self.fake.listen = {702: 5173}
                self.panes = self.panes[:1]
                self.sweep.quiet.clear()
                self.go()
                self.go(30)
                self.assertEqual([pid for pid, _ in self.killed], [700, 701, 702])

    def test_someone_connected_restarts_the_wait(self):
        self.close_b()
        self.go()
        self.fake.linked = [(700, 8115, 60000)]
        self.go(20)
        self.fake.linked = []
        self.go(20)
        self.go(20)
        self.assertEqual(self.killed, [])
        self.go(10)
        self.assertEqual(len(self.killed), 1)

    def test_browser_database_and_shared_proxy_it_started_are_left_alone(self):
        self.fake.rows += [(701, 700, "10:00", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --headless"),
                           (702, 701, "10:00", "node helper-of-chrome.js"), (703, 700, "10:00", "/opt/pg/bin/postgres -D x"),
                           (704, 700, "10:00", "node /x/cdp-proxy.mjs"), (705, 700, "10:00", "python3 worker.py")]
        self.close_b()
        self.go()
        self.go(30)
        self.assertEqual([pid for pid, _ in self.killed], [700, 705])

    def test_short_visits_show_up_as_extra_calls(self):
        """来访的人连一下就走，抽查那一刻没有连接。实测空转每秒 2 次系统调用，打开一个小文件最少只多 18 次。"""
        self.close_b()
        self.rate[700], self.count[700] = 2, 5000
        for minute in range(0, 60, 5):
            self.count[700] += 18 if minute in (15, 40) else 0
            self.go(5)
        self.assertEqual(self.killed, [])
        self.go(5)
        self.go(5)
        self.go(5)
        self.assertEqual(len(self.killed), 1)

    def test_child_that_is_replaced_does_not_hold_it_forever(self):
        """热重载把工作子进程换掉一个：新的从头量自己的空转速度，不拿旧的比。"""
        self.close_b()
        self.rate[700], self.count[700] = 2, 5000
        self.fake.rows.append((701, 700, "00:10", "python3 worker.py"))
        self.rate[701], self.count[701] = 1, 90000
        self.go()
        self.go(5)
        self.fake.rows[-1] = (702, 700, "00:10", "python3 worker.py")
        self.rate.pop(701), self.count.pop(701)
        self.rate[702], self.count[702] = 40, 300
        for _ in range(6):
            self.go(5)
        self.assertEqual({pid for pid, _ in self.killed}, {700, 702})  # 假进程不会真退出，会再请一次

    def test_spared_by_program_name_not_by_path(self):
        for cmd, want in (("/Applications/Chromium.app/Contents/MacOS/Chromium --type=renderer", True), ("postgres: writer process", True),
                          ("/opt/x/mariadbd -D /tmp/a", True), ("/Users/x/.local/share/claude/versions/2.1.358 --resume", True), ("claude -p", True),
                          ("node /x/cdp-proxy.mjs", True), ("node /Users/x/.claude/worktrees/a/node_modules/.bin/vite --host", False),
                          ("python3 -m http.server 8000 -d /private/tmp/claude-501/x", False), ("sh -c next dev", False), ("node /x/ledger.js", False)):
            with self.subTest(cmd):
                self.assertIs(sweep._spared(cmd), want)

    def test_session_that_moved_or_was_taken_over_keeps_its_preview(self):
        cases = {
            "窗口换号，会话还是那个": lambda: self.panes.append(("w2:pZ", "sid-old", None, None)),
            "台账里那条线还开着": lambda: self.parked.add("sid-old"),
            "新会话在同一个工作树接着干": lambda: self.panes.append(("w2:pZ", "sid-new", "/Users/x", "/Users/x/repo/.claude/worktrees/a/web")),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.panes, self.parked = self.panes[:1], set()
                change()
                self.go()
                self.go(40)
                self.assertEqual(self.killed, [])

    def test_outgoing_database_connection_is_not_a_visitor(self):
        self.fake.linked = [(700, 60001, 55432)]
        self.close_b()
        self.go()
        self.go(30)
        self.assertEqual(len(self.killed), 1)

    def test_never_touched(self):
        self.close_b()
        base = self.fake.rows[0]
        cases = {
            "窗口没见过（看板启动前就关了）": lambda: self.fake.env.update({700: "w9:pOLD"}),
            "停放的线": lambda: self.parked.add("w1:pB"),
            "目录在正式仓库里": lambda: self.fake.cwd.update({700: str(Path.home())}),
            "没在听端口": lambda: self.fake.listen.clear(),
            "父进程还在": lambda: self.fake.rows.__setitem__(0, (700, 50, *base[2:])),
            "浏览器": lambda: self.fake.rows.__setitem__(0, (*base[:3], "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --x")),
            "共用代理": lambda: self.fake.rows.__setitem__(0, (*base[:3], "node /x/cdp-proxy.mjs")),
            "窗口列表读不到": lambda: setattr(self, "panes", None),
            "窗口列表是空的": lambda: setattr(self, "panes", []),
            "台账读不到": lambda: setattr(self, "parked", None),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.fake.rows, self.fake.listen, self.fake.env = [base], {700: 8115}, {700: "w1:pB"}
                self.fake.cwd, self.panes, self.parked = {700: "/Users/x/repo/.claude/worktrees/a"}, self.panes and self.panes[:1] or [("w1:pA", None, None, None)], set()
                self.sweep.quiet.clear()
                self.killed.clear()
                change()
                self.go()
                self.go(40)
                self.assertEqual(self.killed, [])

    def test_seen_panes_survive_restart(self):
        self.make()
        self.close_b()
        self.go()
        self.go(30)
        self.assertEqual(len(self.killed), 1)


class LedgerTests(unittest.TestCase):
    def test_open_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tasks.json"
            self.assertIsNone(sweep.open_lines(path))
            path.write_text(json.dumps({"tasks": [{"state": "parked", "parked": {"old_pane": "w1:pB"}}, {"state": "running", "pane": "w1:pD", "session": "sid-d"},
                                                  {"state": "closed", "pane": "w1:pC", "session": "sid-c"}]}))
            self.assertEqual(sweep.open_lines(path), {"w1:pB", "w1:pD", "sid-d"})


if __name__ == "__main__":
    unittest.main()
