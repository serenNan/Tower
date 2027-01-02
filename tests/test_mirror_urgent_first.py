"""「急」的任务线资源优先：它干活时别的任务线的命令让路，停下就恢复；它自己的测试不降到后台。"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.web.core import mirror_heavy_guard as g
from tower_app.features.web.core import mirror_urgent_first as first

ME = os.getuid()
CLAUDE = "/Users/x/.local/bin/claude --model opus"
PS = [  # pid ppid uid pgid command
    (10, 1, ME, 10, CLAUDE), (11, 10, ME, 11, "/bin/zsh -c source snap.sh && eval 'make build'"), (12, 11, ME, 11, "make build"),
    (13, 11, ME, 11, "/opt/homebrew/bin/python3 -m pytest -q"), (14, 10, ME, 10, "node /x/mcp-server.js"),
    (20, 1, ME, 20, CLAUDE), (21, 20, ME, 21, "/bin/zsh -c source snap.sh && eval 'npm run build'"), (22, 21, ME, 21, "node build.js"),
    (23, 21, ME, 21, "/opt/homebrew/bin/python3 -m unittest tests.test_x"), (24, 20, ME, 20, "node /x/mcp-server.js"),
    (30, 1, ME, 30, CLAUDE), (31, 30, ME, 31, "/bin/bash -c ./deploy.sh"), (32, 31, ME, 31, "ssh host"),
    (40, 1, ME, 40, "/opt/homebrew/lib/node_modules/@openai/codex/bin/codex -m gpt"), (41, 40, ME, 41, '/bin/zsh -lc "cargo build"'),
    (50, 1, ME, 50, "/Applications/Safari.app/Contents/MacOS/Safari"), (51, 50, ME, 50, "/bin/sh -c something"),
]
PANES = {10: "甲", 20: "乙", 30: "台", 40: "丙"}


def lines(urgent=("甲",), working=("甲",)):
    return {p: first.Line(urgent=p in urgent, working=p in working, task=p != "台") for p in PANES.values()}


class Fake:
    """假的 ps / taskpolicy / renice：记下每个进程现在是什么优先级。"""

    def __init__(self, rows=PS):
        self.rows, self.level, self.calls, self.env_reads, self.broken = list(rows), {}, [], 0, set()

    def __call__(self, cmd, **_):
        out = ""
        if cmd[0] == "ps" and "-E" in cmd:
            self.env_reads += 1
            out = "\n".join(f"{p} claude HERDR_PANE_ID={PANES[p]} HOME=/x" for p in map(int, cmd[-1].split(",")) if p in PANES)
        elif cmd[0] == "ps":
            out = "\n".join(" ".join(map(str, r)) for r in self.rows)
        else:
            self.calls.append(cmd)
            self.level[int(cmd[-1])] = "后台"
        return subprocess.CompletedProcess(cmd, 0, out, "")

    def setpriority(self, which, pid, value):
        self.calls.append((which, pid, value))
        if pid in self.broken:
            raise OSError("坏了")
        self.level[pid] = {(4, 0x1000): "后台", (4, 0): "原速", (os.PRIO_PROCESS, 10): "靠前"}[which, value]

    def at(self, level):
        return {pid for pid, now in self.level.items() if now == level}


class Case(unittest.TestCase):
    def setUp(self):
        self.log = Path(self.enterContext(tempfile.TemporaryDirectory())) / "g.log"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_HEAVY_GUARD_LOG": str(self.log)}))
        os.environ.pop("TOWER_URGENT_FIRST", None)
        self.now, self.lines, self.run = 0.0, lines(), Fake()
        self.guard = self.new()

    def new(self):
        return g.Guard(run=self.run, me=999, clock=lambda: self.now, lines=lambda: self.lines, setpriority=self.run.setpriority)

    def scan(self, **kw):
        if kw:
            self.lines = lines(**kw)
        self.run.calls.clear()
        self.guard.scan()

    def settle(self, **kw):
        """「急」的停下并过了缓冲。"""
        self.scan(**kw)
        self.now += first.HOLD + 1
        self.scan()


SIM = "/Library/Developer/CoreSimulator/Volumes/iOS_22C150/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 18.2.simruntime/Contents/x"
PHONES = [(60, 1, ME, 60, "launchd_sim /Users/x/Library/Developer/CoreSimulator/Devices/A/data/var/run/launchd_bootstrap.plist"), (61, 60, ME, 61, SIM),
          (62, 1, ME, 62, "/Applications/Xcode.app/Contents/Developer/usr/bin/ibtoold --sending-client-environment"), (63, 60, ME + 1, 63, SIM),
          (64, 1, ME, 64, "/usr/bin/tail -f /Users/x/Library/Logs/CoreSimulator/a.log")]


class SpeechTests(Case):
    """这台电脑要念话：那几秒里各会话的命令、开着的模拟手机都让路，念完恢复。"""

    def setUp(self):
        super().setUp()
        self.run.rows += PHONES

    def speak(self, on=True):
        self.run.calls.clear()
        self.guard.scan(speech=on)

    def test_everyone_yields_while_speaking(self):
        self.lines = lines(urgent=("甲",), working=("甲",))
        self.scan()
        self.assertFalse({60, 61, 62} & self.run.at("后台"))                    # 平时模拟手机照跑
        self.speak()
        self.assertEqual(self.run.at("后台"), {11, 12, 13, 21, 22, 23, 41, 60, 61, 62})      # 标了「急」的也让
        self.assertFalse({10, 14, 31, 50, 63, 64} & self.run.at("后台"))      # 会话本身、常驻台、用户的应用、别人的、只是提到的都不动
        self.speak()
        self.assertEqual(self.run.calls, [])
        self.assertIn("给念话让路", self.log.read_text())
        self.assertIn("模拟手机", self.log.read_text())

    def test_back_to_normal_after_speaking(self):
        self.lines = lines(urgent=("甲",), working=("甲",))
        self.scan()
        self.speak()
        self.speak(False)
        self.assertEqual(self.run.at("后台"), {21, 22, 23, 41})                  # 「急」的还在干活，别人接着让它
        self.assertEqual(self.run.at("靠前"), {13})
        self.assertLessEqual({11, 12, 60, 61, 62}, self.run.at("原速"))
        for _ in range(first.SWEEP + 1):
            self.speak(False)
        self.assertEqual(self.run.calls, [])

    def test_simulator_processes_born_while_speaking_recover(self):
        """模拟手机不停地起新进程，各自成一组：念完那一刻刚冒出来的继承了后台档，也要恢复。"""
        self.lines = lines(urgent=(), working=())
        self.speak()
        self.run.rows.append((65, 60, ME, 65, SIM))
        self.run.level[65] = "后台"
        self.speak(False)
        self.assertIn(65, self.run.at("原速"))
        self.run.rows.append((66, 60, ME, 66, SIM))                             # 恢复的瞬间又生一个
        self.run.level[66] = "后台"
        self.speak(False)
        self.assertIn(66, self.run.at("原速"))
        for _ in range(first.SWEEP + 1):
            self.speak(False)
        self.assertEqual(self.run.calls, [])

    def test_switched_off(self):
        with mock.patch.dict(os.environ, {"TOWER_URGENT_FIRST": "0"}):
            self.speak()
        self.assertEqual(self.run.at("后台"), {13, 23})

    def test_nobody_urgent(self):
        self.lines = lines(urgent=(), working=())
        self.speak()
        self.assertEqual(self.run.at("后台"), {11, 12, 13, 21, 22, 23, 41, 60, 61, 62})
        self.speak(False)
        self.assertEqual(self.run.at("后台"), {13, 23})                          # 测试本来就在后台

    def test_simulators_recover_after_a_board_restart(self):
        self.lines = lines(urgent=(), working=())
        self.speak()
        self.guard = self.new()
        self.speak(False)
        self.assertFalse({60, 61, 62} & self.run.at("后台"))

    def test_speaking_wakes_the_guard_at_once(self):
        seen, began, woke = [], threading.Event(), threading.Event()

        class Spy:
            run_id = "x"

            def scan(self, speech=False):
                seen.append(speech)
                began.set()
                if speech:
                    woke.set()
                    raise SystemExit  # 看到就收线程
        with mock.patch.multiple(g, _speech=0.0, _wake=threading.Event(), INTERVAL=30):
            threading.Thread(target=g._loop, args=(Spy(),), daemon=True).start()
            self.assertTrue(began.wait(5))
            g.speaking(5)
            self.assertTrue(woke.wait(5))                                       # 不等下一轮的 5 秒
            self.assertEqual(seen, [False, True])
            until = g._speech
            g.speaking(1)
            self.assertEqual(g._speech, until)                                  # 短的不把长的截掉


class YieldTests(Case):
    def test_other_lines_commands_yield_and_nothing_else(self):
        self.scan()
        self.assertEqual(self.run.at("后台"), {21, 22, 23, 41})
        self.assertEqual(self.run.at("靠前"), {13})
        self.assertFalse({10, 14, 20, 24, 30, 31, 32, 40, 50, 51} & self.run.at("后台"))
        self.scan()
        self.assertEqual(self.run.calls, [])

    def test_restored_after_urgent_line_stops(self):
        self.scan()
        self.scan(working=())
        self.now += first.HOLD - 1
        self.scan()
        self.assertEqual(self.run.calls, [])  # 刚停先不动，免得一停一跑来回切
        self.now += 2
        self.scan()
        self.assertEqual(self.run.at("后台"), {23})  # 测试照旧在后台
        self.assertEqual({21, 22, 41} - self.run.at("原速"), set())
        self.assertIn("恢复", self.log.read_text())

    def test_nobody_yields_without_urgent_line(self):
        self.settle(urgent=(), working=("甲", "乙"))
        self.assertEqual(self.run.at("后台"), {13, 23})

    def test_becoming_urgent_lifts_its_own_commands(self):
        self.scan()
        self.scan(urgent=("甲", "乙"), working=("甲", "乙"))
        self.assertFalse({21, 22, 23} & self.run.at("后台"))
        self.assertIn(23, self.run.at("靠前"))
        self.assertIn((4, 23, 0), self.run.calls)

    def test_losing_the_mark_sends_heavy_work_back(self):
        self.scan()
        self.scan(urgent=("乙",), working=("乙",))
        self.assertEqual(self.run.at("后台"), {11, 12, 13, 41})

    def test_detached_children_are_restored_too(self):
        """命令让路后又放出脱离会话的后台进程：它继承了低优先级，会话树里却找不到它。"""
        self.scan()
        self.run.rows = [r for r in PS if r[0] not in (21, 22, 23)] + [(25, 1, ME, 21, "python3 serve.py")]
        self.scan()
        self.assertNotIn(25, self.run.at("原速"))
        self.settle(working=())
        self.assertIn(25, self.run.at("原速"))
        self.scan()
        self.scan()
        self.assertEqual(self.run.calls, [])  # 恢复一次就够，不每轮重复

    def test_detached_children_survive_a_board_restart(self):
        self.scan()
        self.run.rows = [r for r in PS if r[0] not in (21, 22, 23)] + [(25, 1, ME, 21, "python3 serve.py")]
        self.lines, self.guard = lines(urgent=(), working=()), self.new()
        self.scan()
        self.assertIn(25, self.run.at("原速"))

    def test_children_born_during_restore_are_caught(self):
        """扫描之后、父进程恢复之前又生出来的子进程继承了后台档，当轮看不到。"""
        self.scan()
        self.settle(working=())
        self.run.rows += [(26, 22, ME, 21, "node worker.js")]
        self.scan()
        self.run.rows += [(27, 26, ME, 21, "node grandchild.js")]
        self.scan()
        self.assertEqual({26, 27} - self.run.at("原速"), set())
        for _ in range(first.SWEEP):
            self.scan()
        self.run.rows += [(28, 22, ME, 21, "node late.js")]
        self.scan()
        self.assertEqual(self.run.calls, [])  # 复查只做几轮

    def test_agent_started_by_a_command_follows_that_command(self):
        """命令里再起的 AI（codex exec、claude -p）跟着命令一起让、一起恢复；别的窗格的会话不跟。"""
        self.run.rows += [(60, 21, ME, 21, "/x/bin/codex exec hi"), (61, 60, ME, 21, "node mcp.js"), (10, 21, ME, 10, CLAUDE)]
        self.run.rows = [r for r in self.run.rows if r != PS[0]]
        PANES[60] = "乙"
        self.addCleanup(PANES.pop, 60)
        self.scan()
        self.assertTrue({60, 61} <= self.run.at("后台"))
        self.assertFalse({10, 14} & self.run.at("后台"))
        self.settle(working=())
        self.assertTrue({60, 61} <= self.run.at("原速"))

    def test_one_failure_does_not_block_the_rest(self):
        self.run.broken = {21}
        self.scan()
        self.assertTrue({22, 23, 41} <= self.run.at("后台"))
        self.run.broken = set()
        self.scan()
        self.assertIn(21, self.run.at("后台"))  # 下一轮补上

    def test_log_never_keeps_other_commands_text(self):
        self.run.rows += [(29, 21, ME, 21, "curl -H 'Authorization: Bearer SECRET123' https://x")]
        self.settle()
        self.settle(working=())
        self.assertNotIn("SECRET123", self.log.read_text())
        self.assertIn("curl(29)", self.log.read_text())

    def test_board_restart_restores_what_the_last_one_lowered(self):
        self.scan()
        self.lines = lines(urgent=(), working=())
        self.guard = self.new()
        self.scan()
        self.assertEqual({21, 22, 41} - self.run.at("原速"), set())

    def test_unknown_session_state_changes_nothing(self):
        self.scan()
        self.lines = None
        self.now += first.HOLD + 1
        self.scan()
        self.assertEqual(self.run.calls, [])

    def test_restart_before_sessions_are_ready_still_restores_later(self):
        self.scan()
        self.lines, self.guard = None, self.new()
        self.scan()
        self.scan(urgent=(), working=())
        self.assertEqual({21, 22, 41} - self.run.at("原速"), set())

    def test_switch_off(self):
        with mock.patch.dict(os.environ, TOWER_URGENT_FIRST="0"):
            self.scan()
        self.assertEqual(self.run.at("后台"), {13, 23})

    def test_pane_lookup_only_for_new_sessions(self):
        self.scan()
        self.scan()
        self.assertEqual(self.run.env_reads, 1)

    def test_broken_session_reader_keeps_old_guard_working(self):
        guard = g.Guard(run=self.run, me=999, lines=mock.Mock(side_effect=RuntimeError("坏了")), setpriority=self.run.setpriority)
        guard.scan()
        self.assertEqual(self.run.at("后台"), {13, 23})
        self.assertIn("坏了", self.log.read_text())


class LinesTests(unittest.TestCase):
    def test_reads_marks_from_session_rows(self):
        rows = [dict(id="a", line_tag="urgent", line="run", line_task=True), dict(id="b", line_tag="normal", line="you", line_task=True),
                dict(id="c", line_tag="normal", line="run", line_task=False)]
        got = first.read(lambda: [("组", rows)], lambda _: {})
        self.assertEqual(got, {"a": first.Line(True, True, True), "b": first.Line(False, False, True), "c": first.Line(False, True, False)})
        self.assertIsNone(first.read(lambda: None, lambda _: {}))

    def test_leftover_background_command_is_not_work(self):
        """回放：会话早停了，只挂着一条跑了 192 分钟的后台命令，不能让别人一直让。"""
        from tower_app.features.web.home import line_status as ls
        for pending, want in (({"shells": 1, "shell_since": time.time() - 192 * 60}, False), ({"shells": 1, "shell_since": time.time() - 60}, True),
                              ({"shells": 2, "shell_since": time.time() - 192 * 60, "last": time.time() - 60}, True),  # 旧服务 + 刚起的测试
                              ({"shells": 2, "shell_since": time.time() - 192 * 60, "last": time.time() - 700}, False),
                              ({"shells": 1, "monitors": 1, "shell_since": time.time() - 60}, False),
                              ({"shells": 2, "monitors": 1, "shell_since": time.time() - 60}, True), ({"agents": 1, "agent_since": time.time() - 60}, True)):
            with self.subTest(pending):
                ls.reset()
                groups = [("组", [{"id": "a", "status": "做完", "name": "#1 x"}])]
                ls.annotate(groups, {"a": {"quadrant": "q1"}}, 0, lambda _: pending)
                self.assertEqual(first.read(lambda: groups, ls.info)["a"], first.Line(True, want, True))
        ls.reset()


@unittest.skipUnless(sys.platform == "darwin", "只有 Mac 有 taskpolicy")
class RealTests(Case):
    def test_real_process_goes_down_and_comes_back(self):
        """真进程走一遍：让路时降到后台档，恢复后回来。本机在跑的看板也可能恰好来降它，所以给三次机会。"""
        seen = []
        for _ in range(3):
            seen.append(self.round_trip())
            if seen[-1][0] == seen[-1][2] > seen[-1][1]:
                return
        if all(max(row) <= 4 for row in seen):
            self.skipTest("整个测试被包装命令压在后台档，抬不回来；要直接跑才测得到")
        self.fail(f"原来 / 让路时 / 恢复后的优先级：{seen}")

    def round_trip(self):
        p = subprocess.Popen(["/bin/sh", "-c", "sleep 30; :"], start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(lambda: os.killpg(p.pid, 9))
        subprocess.run(["taskpolicy", "-B", "-p", str(p.pid)], check=True)  # 测试自己可能就在后台档里跑，先抬回来
        time.sleep(.2)

        def pri():
            return int(subprocess.run(["ps", "-o", "pri=", "-p", str(p.pid)], capture_output=True, text=True).stdout)

        self.run.rows = [(10, 1, ME, 10, CLAUDE), (20, 1, ME, 20, CLAUDE), (p.pid, 20, ME, p.pid, "/bin/sh -c sleep")]
        self.lines = lines()
        self.guard = g.Guard(run=self.run, me=999, clock=lambda: self.now, lines=lambda: self.lines)
        got = [pri()]
        self.guard.scan()
        got.append(pri())
        self.lines = lines(working=())
        self.guard.scan()
        self.now += first.HOLD + 1
        self.guard.scan()
        return [*got, pri()]


if __name__ == "__main__":
    unittest.main()
