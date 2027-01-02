"""测试跑完不在系统临时目录留东西。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import _tmp_root

REPO = Path(__file__).resolve().parents[1]


class TmpRoot(unittest.TestCase):
    def run_child(self, base, code):
        return subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=REPO, capture_output=True, text=True,
                              env={**os.environ, "TMPDIR": base}, timeout=60)

    def setUp(self):
        self.base = self.enterContext(tempfile.TemporaryDirectory(prefix="base-"))

    def test_forgotten_files_vanish_on_exit_including_subprocess(self):
        run = self.run_child(self.base, "import tests,tempfile,subprocess,sys\n"
                             "a=tempfile.mkdtemp();f=tempfile.mkstemp()[1]\n"
                             "b=subprocess.check_output([sys.executable,'-c','import tempfile;print(tempfile.mkdtemp())'],text=True).strip()\n"
                             "import os;assert all(os.path.exists(x) for x in (a,b,f));print(a,b,f)")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(all(p.startswith(os.path.realpath(self.base)) or p.startswith(self.base) for p in run.stdout.split()))
        self.assertEqual(os.listdir(self.base), [])

    @unittest.skipIf(os.name == "nt", "Windows 没有 fork")
    def test_forked_child_exit_keeps_parent_dir(self):
        run = self.run_child(self.base, "import tests,tempfile,os,sys\npid=os.fork()\n"
                             "if not pid: sys.exit(0)\nos.waitpid(pid,0)\nassert os.path.isdir(tempfile.gettempdir())")
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipIf(os.name == "nt", "Windows 不清旧目录")
    def test_sweep_removes_only_dead_runs(self):
        dead = subprocess.Popen([sys.executable, "-c", ""])
        dead.wait()
        names = {"gone": f"{_tmp_root.PREFIX}{dead.pid}-abcd1234", "live": f"{_tmp_root.PREFIX}{os.getpid()}-abcd1234", "other": "tmpabcd1234"}
        for n in names.values():
            Path(self.base, n, "x").mkdir(parents=True)
        _tmp_root.sweep(self.base)
        self.assertEqual(sorted(os.listdir(self.base)), sorted([names["live"], names["other"]]))


if __name__ == "__main__":
    unittest.main()
