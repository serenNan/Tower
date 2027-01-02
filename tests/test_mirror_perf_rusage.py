"""直接读进程真实内存：对本机真进程核数，跟系统 footprint 命令对一次。"""
import os
import re
import subprocess
import sys
import unittest

from tower_app.features.web.core.mirror_perf_rusage import read_footprints, read_syscalls

M = 1024 ** 2


class ReadFootprintsTests(unittest.TestCase):
    def test_tracks_real_allocation(self):
        before = read_footprints([os.getpid()])[os.getpid()]
        block = bytearray(os.urandom(M)) * 64
        after = read_footprints([os.getpid()])[os.getpid()]
        self.assertGreater(after - before, 60 * M)
        self.assertLess(after - before, 80 * M)
        del block

    def test_matches_system_tool(self):
        child = subprocess.Popen([sys.executable, "-c", "b=bytearray(b'x'*(50<<20));print(1,flush=True);input()"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            child.stdout.readline()
            tool = subprocess.run(["footprint", "--noCategories", "-f", "bytes", "-p", str(child.pid)],
                                  capture_output=True, text=True, timeout=30).stdout
            want = int(re.search(r"Footprint:\s*(\d+)", tool).group(1))
            self.assertAlmostEqual(read_footprints([child.pid])[child.pid], want, delta=M)
        finally:
            child.communicate("\n", timeout=30)

    def test_missing_and_foreign_pids_are_skipped(self):
        child = subprocess.Popen(["true"])
        child.wait()
        self.assertEqual(read_footprints([child.pid, 1]), {})  # 1 号进程归系统，普通用户读不到
        self.assertEqual(read_footprints([]), {})

    def test_syscalls_grow_with_work_and_missing_pid_is_none(self):
        child = subprocess.Popen([sys.executable, "-uc", "import os\nprint(1)\ninput()\nfor _ in range(500): os.stat('/')\nprint(2)\ninput()"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            child.stdout.readline()
            before = read_syscalls(child.pid)
            child.stdin.write("\n"), child.stdin.flush()
            child.stdout.readline()
            self.assertTrue(500 <= read_syscalls(child.pid) - before < 700)
        finally:
            child.communicate("\n", timeout=30)
        self.assertIsNone(read_syscalls(child.pid))


if __name__ == "__main__":
    unittest.main()
