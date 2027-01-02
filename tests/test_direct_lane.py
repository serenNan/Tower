"""直接跑的单测领位子：满了要等、退出即还、嵌套不卡死、等到点放行。都用真子进程加载 tests 包，锁目录是临时的。"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app.features.coordination import direct_lane as lane

ROOT = Path(__file__).resolve().parents[1]
HOLD = "import tests, sys; print('in', flush=True); sys.stdin.read()"
MARKS = ("TOWER_TEST_LANE", "TOWER_TEST_RUN_ID", "TOWER_TEST_PARENT_TICKET", "TOWER_TEST_DIRECT_LANE",
         "TOWER_TEST_DIRECT_WAIT", "PYTEST_XDIST_WORKER", "TOWER_TEST_URGENT", "HERDR_PANE_ID")


@unittest.skipUnless(sys.platform == "darwin", "只在 Mac 上限")
class DirectLaneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if k not in MARKS}
        self.env.update(TOWER_TEST_LOCK_DIR=str(self.dir / "locks"), TOWER_TEST_MODE_FILE=str(self.dir / "mode"),
                        TOWER_TEST_LOG=str(self.dir / "t.log"), TOWER_TEST_DIRECT_WAIT="30")  # 退化时别卡满 5 分钟

    def start(self, code=HOLD, **env):
        p = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env={**self.env, **env}, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.finish, p)
        return p

    def finish(self, p):
        if p.returncode is None:
            p.kill()
            p.communicate()

    def fill(self, n=3, **env):
        held = [self.start(**env) for _ in range(n)]
        for p in held:
            self.assertEqual(p.stdout.readline(), "in\n")
        return held

    def got_in(self, p, within):
        """within 秒内进没进去。"""
        lines = []
        t = threading.Thread(target=lambda: lines.append(p.stdout.readline()), daemon=True)
        t.start()
        t.join(within)
        p.reader = (t, lines)
        return lines == ["in\n"]

    def later(self, p, within=10):
        t, lines = p.reader
        t.join(within)
        return lines == ["in\n"]

    def test_fourth_waits_and_enters_when_one_exits(self):
        held = self.fill()
        p = self.start()
        self.assertFalse(self.got_in(p, 1.5))
        self.assertIn("3 条", p.stderr.readline())
        held[0].stdin.close()
        self.assertTrue(self.later(p))
        p.communicate()
        self.assertRegex((self.dir / "t.log").read_text(), r"direct waited=\d+s got=lane")

    def test_urgent_line_takes_the_next_lane(self):
        held = self.fill()
        plain = [self.start() for _ in range(4)]  # 多几个，免得碰巧先轮到急的
        self.assertFalse(any([self.got_in(p, .55) for p in plain]))  # 和下面的 1.3 错开半秒一次的轮询，让普通的先来取
        urgent = self.start(TOWER_TEST_URGENT="1")
        self.assertFalse(self.got_in(urgent, 1.3))
        held[0].stdin.close()
        self.assertTrue(self.later(urgent))
        self.assertFalse(any([self.later(p, .4) for p in plain]))
        held[1].stdin.close()
        self.assertTrue(any([self.later(p, 2) for p in plain]))

    def test_killed_holder_gives_lane_back(self):
        held = self.fill()
        p = self.start()
        self.assertFalse(self.got_in(p, 1))
        held[1].kill()
        self.assertTrue(self.later(p))

    def test_waiting_too_long_runs_anyway(self):
        self.fill()
        p = self.start(TOWER_TEST_DIRECT_WAIT="1")
        self.assertTrue(self.got_in(p, 10))
        p.communicate()
        self.assertIn("got=timeout", (self.dir / "t.log").read_text())

    def test_nested_test_process_does_not_take_another_lane(self):
        self.fill(2)
        nested = ("import tests, subprocess, sys; "
                  "print(subprocess.run([sys.executable, '-c', 'import tests; print(\"in\")'], "
                  "capture_output=True, text=True).stdout, end='', flush=True)")
        self.assertTrue(self.got_in(self.start(nested), 10))

    def test_full_run_waits_only_once(self):
        """全量入口每个模块单起进程：位子一直占满时整轮只等一次，不是每个模块各等一次。"""
        self.fill()
        code = ("import sys; from pathlib import Path; sys.path.insert(0, 'tests'); import run_all; "
                f"run_all.TIMES = Path({str(self.dir / 'times.json')!r}); run_all.MAX_LOAD = 1e9; "
                "print('in' if run_all.main(['test_mirror_workbuddy_parse', 'test_run_all']) == 0 else 'bad')")
        out = self.start(code, TOWER_TEST_DIRECT_WAIT="1", PYTHONUNBUFFERED="1").communicate(timeout=60)[0]
        self.assertIn("2 个模块", out)
        self.assertTrue(out.endswith("in\n"), out)
        self.assertEqual((self.dir / "t.log").read_text().count("got=timeout"), 1)

    def test_stuck_gate_does_not_block_forever(self):
        """闸门锁被别的进程卡住时，也按最长等待放行。"""
        import fcntl
        (self.dir / "locks").mkdir()
        with (self.dir / "locks/admission.lock").open("a") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            self.assertTrue(self.got_in(self.start(TOWER_TEST_DIRECT_WAIT="1"), 20))

    def test_unlimited_callers_skip(self):
        self.fill()
        for env in ({"TOWER_TEST_RUN_ID": "x"}, {"TOWER_TEST_PARENT_TICKET": "{}"}, {"PYTEST_XDIST_WORKER": "gw0"},
                    {"TOWER_TEST_DIRECT_LANE": "0"}):
            with self.subTest(env):
                self.assertTrue(self.got_in(self.start(**env), 10))

    def test_broken_lock_dir_still_runs_and_says_so(self):
        (self.dir / "locks").write_text("不是目录")
        p = self.start()
        self.assertTrue(self.got_in(p, 10))
        self.assertIn("领位子失败", p.communicate()[1])

    def test_lanes_follow_mode_and_count_holders_after_downgrade(self):
        with patch.dict(os.environ, self.env):
            for mode, lanes in (("2", 3), ("4", 4), ("8", 8)):
                (self.dir / "mode").write_text(mode)
                fds = []
                while len(fds) < 9 and (fd := lane.take()) is not None:
                    fds.append(fd)
                self.assertEqual(len(fds), lanes, mode)
                if mode == "8":  # 降档后还在跑的仍算数：剩 3 条占着就不再放
                    (self.dir / "mode").write_text("2")
                    for fd in fds[:5]:
                        os.close(fd)
                    self.assertIsNone(lane.take())
                    os.close(fds[5])
                    fds = [*fds[6:], lane.take()]
                    self.assertIsNotNone(fds[-1])
                for fd in fds:
                    os.close(fd)


if __name__ == "__main__":
    unittest.main()
