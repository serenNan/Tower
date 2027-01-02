"""整份保存公共件：读的人只会看到旧的或新的；失败不伤旧文件、不留临时文件。"""
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.web.core import safe_save


class SafeSaveTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.dir / "新目录" / "数据.json"

    def left(self):
        return sorted(p.name for p in self.file.parent.iterdir())

    def test_text_and_bytes_and_missing_folder(self):
        safe_save.write(self.file, "中文\n")
        self.assertEqual(self.file.read_bytes(), "中文\n".encode())
        safe_save.write(str(self.file), b"\x00\r\n")
        self.assertEqual(self.file.read_bytes(), b"\x00\r\n")
        self.assertEqual(self.left(), ["数据.json"])

    def test_failure_keeps_the_old_file_and_leaves_nothing_behind(self):
        safe_save.write(self.file, "旧")
        for name in ("replace", "fsync"):
            with self.subTest(name=name), mock.patch.object(safe_save.os, name, side_effect=OSError(28, "磁盘满")):
                with self.assertRaises(OSError):
                    safe_save.write(self.file, "新", sync=True)
                self.assertEqual((self.file.read_text(), self.left()), ("旧", ["数据.json"]))
        with self.assertRaises(UnicodeEncodeError):
            safe_save.write(self.file, "\ud800")
        self.assertEqual((self.file.read_text(), self.left()), ("旧", ["数据.json"]))

    def mode(self):
        return stat.S_IMODE(self.file.stat().st_mode)

    def test_mode_is_kept_and_new_files_are_private(self):
        safe_save.write(self.file, "a")
        self.assertEqual(self.mode(), 0o600)
        self.file.chmod(0o644)
        safe_save.write(self.file, "b")
        self.assertEqual(self.mode(), 0o644)
        safe_save.write(self.file, "c", mode=0o755)
        self.assertEqual(self.mode(), 0o755)

    def test_a_link_is_replaced_without_borrowing_its_targets_mode(self):
        target = self.dir / "别处"
        target.write_text("原")
        target.chmod(0o666)
        self.file.parent.mkdir()
        self.file.symlink_to(target)
        safe_save.write(self.file, "新")
        self.assertEqual((self.mode(), self.file.is_symlink(), target.read_text()), (0o600, False, "原"))

    def test_sync_reaches_the_disk_before_the_swap(self):
        steps = []
        real = os.replace
        with mock.patch.object(safe_save.os, "fsync", side_effect=lambda fd: steps.append("落盘")), \
                mock.patch.object(safe_save.os, "replace", side_effect=lambda a, b: (steps.append("替换"), real(a, b))):
            safe_save.write(self.file, "a", sync=True)
            safe_save.write(self.file, "a")
        self.assertEqual(steps, ["落盘", "替换", "替换"])

    def test_many_threads_saving_the_same_file(self):
        texts, errors = [str(n) * 20000 for n in range(8)], []

        def run(text):
            try:
                for _ in range(20):
                    safe_save.write(self.file, text)
                    self.assertIn(self.file.read_text(), texts)
            except BaseException as error:  # noqa: BLE001
                errors.append(error)
        threads = [threading.Thread(target=run, args=(t,)) for t in texts]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual((errors, self.left()), ([], ["数据.json"]))


if __name__ == "__main__":
    unittest.main()
