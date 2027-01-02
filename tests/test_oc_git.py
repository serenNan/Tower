"""oc_git 职责对应的回归测试；外部执行器均使用共享夹具。"""
import unittest
import json
import subprocess
from tests.oc_fakes import OcCase

class OcTest(OcCase):
    def test_readonly_detects_worktree_change(self):
        r = self.oc("s1", str(self.brief), FAKE_TOUCH=str(self.repo / "new.txt"))
        self.assertIn("⚠⚠ 只读任务改动了工作树", r.stdout)
        self.assertIn("new.txt", r.stdout)


    def test_readonly_detects_content_change_of_dirty_file(self):
        (self.repo / "a.py").write_text("x = 2\n")   # 开跑前已脏，porcelain 不变也得抓到
        r = self.oc("s1", str(self.brief), FAKE_TOUCH=str(self.repo / "a.py"))
        self.assertIn("⚠⚠", r.stdout)


    def test_write_refused_in_main_worktree(self):
        r = self.oc("w1", "--write", str(self.brief))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("worktree", r.stderr)
        self.assertFalse(self.log.exists())


    def test_write_in_linked_worktree_lists_changes(self):
        wt = self.tmp / "wt"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-q", str(wt)], check=True, capture_output=True)
        for herdr in ("0", "1"):
            with self.subTest(HERDR_ENV=herdr):
                r = self.oc("w1", "--write", str(self.brief), cwd=wt, HERDR_ENV=herdr, FAKE_TOUCH=str(wt / "made.py"))
                self.assertEqual(r.returncode, 0, r.stderr)
                log = self.herdr_log if herdr == "1" else self.log
                argv = json.loads(log.read_text().splitlines()[1 if herdr == "1" else 0])
                self.assertEqual(argv[argv.index("--agent") + 1], "build")
                self.assertIn("made.py", r.stdout)
                self.assertNotIn("⚠⚠", r.stdout)


    def test_fingerprint_includes_head(self):
        r = self.oc("s1", str(self.brief), FAKE_COMMIT="1")
        self.assertIn("⚠⚠", r.stdout)


if __name__ == "__main__":
    unittest.main()
