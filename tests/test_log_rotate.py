import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tower_app.features.web.core.log_rotate as lr  # noqa: E402


class TestLogRotate(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_LOG_DIR": t.name})
        p.start()
        self.addCleanup(p.stop)

    def test_big_file_copied_to_dot1_and_truncated_in_place(self):
        log = self.dir / "ipad-mirror.log"
        log.write_bytes(b"x" * 100)
        with log.open("ab") as held:  # 模拟 launchd 一直开着的追加句柄
            inode = os.fstat(held.fileno()).st_ino
            self.assertEqual(lr.rotate(log, limit=50), True)
            held.write(b"new\n")
        self.assertEqual((self.dir / "ipad-mirror.log.1").read_bytes(), b"x" * 100)
        self.assertEqual(log.read_bytes(), b"new\n")  # 原文件被清空，持有者继续写进同一个 inode
        self.assertEqual(log.stat().st_ino, inode)

    def test_small_or_missing_file_untouched(self):
        log = self.dir / "a.log"
        log.write_bytes(b"x" * 10)
        self.assertFalse(lr.rotate(log, limit=50))
        self.assertFalse(lr.rotate(self.dir / "none.log", limit=50))
        self.assertFalse((self.dir / "a.log.1").exists())

    def test_keeps_only_one_old_copy(self):
        log = self.dir / "a.log"
        (self.dir / "a.log.1").write_bytes(b"old")
        log.write_bytes(b"y" * 100)
        lr.rotate(log, limit=50)
        self.assertEqual((self.dir / "a.log.1").read_bytes(), b"y" * 100)

    def test_rotate_all_covers_launchd_logs_and_swallows_errors(self):
        for n in lr.NAMES:
            (self.dir / n).write_bytes(b"z" * 30)
        with mock.patch.object(lr, "LIMIT", 20), mock.patch.dict(os.environ, {"XPC_SERVICE_NAME": "com.tower.ipad-mirror"}):
            lr.rotate_all()
        for n in lr.NAMES:
            self.assertTrue((self.dir / (n + ".1")).exists(), n)
        with mock.patch.object(lr, "rotate", side_effect=OSError("boom")), \
                mock.patch.dict(os.environ, {"XPC_SERVICE_NAME": "com.tower.ipad-mirror"}):
            lr.rotate_all()  # 轮转失败不能拖垮服务启动

    def test_rotate_all_skipped_outside_launchd_service(self):
        for n in lr.NAMES:
            (self.dir / n).write_bytes(b"z" * 30)
        for label in ("0", ""):
            with mock.patch.object(lr, "LIMIT", 20), mock.patch.dict(os.environ, {"XPC_SERVICE_NAME": label}):
                lr.rotate_all()
        self.assertEqual([p.name for p in self.dir.glob("*.1")], [])


class TestTestEnvIsolation(unittest.TestCase):
    def test_default_log_dir_never_points_into_a_real_repo(self):
        """tests/__init__ 默认把 TOWER_LOG_DIR 指到临时目录；以后谁加真调 main 的测试也伤不到线上日志。"""
        with mock.patch.dict(os.environ, {}, clear=False):
            d = lr.log_dir().resolve()
        self.assertNotIn("/.local", str(d) + "/")
        self.assertFalse(d.is_relative_to(Path(lr._main_repo()).resolve()), d)


if __name__ == "__main__":
    unittest.main()
