"""mirror_model_settings 单测：切模型/档位后把 ~/.claude/settings.json 里被 claude 写入的键还原。文件系统走临时目录。"""
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_model_settings as mms  # noqa: E402
import tower_plugins.ai_claude.settings as ms  # noqa: E402

ORIG = {
    "model": "fable", "effortLevel": "medium", "theme": "dark",
    "env": {"A": "中文"},
    "modelSettings": {"claude-opus-5-5": {"effortLevel": "medium"}, "claude-sonnet-5-5": {"effortLevel": "high"}},
}


def slurp(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def dump(d):
    return json.dumps(d, indent=2, ensure_ascii=False) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = mock.patch.dict(os.environ, {"TOWER_CLAUDE_DIR": self.dir.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.path = os.path.join(self.dir.name, "settings.json")

    def put(self, d, mode=0o600):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(dump(d))
        os.chmod(self.path, mode)

    def get(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)


class TestRestore(Base):
    def test_model_had_value(self):
        self.put(ORIG)
        before = slurp(self.path)
        snap = ms.snapshot()
        self.put(dict(ORIG, model="sonnet"))
        self.assertEqual(ms.restore(snap), (True, ""))
        self.assertEqual(slurp(self.path), before)  # 逐字节还原，含格式

    def test_model_key_was_absent(self):
        d = {k: v for k, v in ORIG.items() if k != "model"}
        self.put(d)
        snap = ms.snapshot()
        self.put(dict(d, model="haiku"))
        self.assertTrue(ms.restore(snap)[0])
        self.assertNotIn("model", self.get())
        self.assertEqual(self.get(), d)

    def test_nested_effort_changed_and_new_model_entry_removed(self):
        self.put(ORIG)
        snap = ms.snapshot()
        cur = json.loads(dump(ORIG))
        cur["modelSettings"]["claude-sonnet-5-5"]["effortLevel"] = "xhigh"
        cur["modelSettings"]["claude-haiku-5-5"] = {"effortLevel": "xhigh"}
        cur["model"] = "haiku"
        self.put(cur)
        self.assertTrue(ms.restore(snap)[0])
        self.assertEqual(self.get(), ORIG)

    def test_modelsettings_absent_before(self):
        d = {k: v for k, v in ORIG.items() if k != "modelSettings"}
        self.put(d)
        snap = ms.snapshot()
        self.put(dict(d, modelSettings={"claude-haiku-5-5": {"effortLevel": "low"}}))
        self.assertTrue(ms.restore(snap)[0])
        self.assertEqual(self.get(), d)

    def test_only_touches_its_keys(self):
        """别的键在切换期间被改了（比如用户改了 theme）不能被还原动作带回去。"""
        self.put(ORIG)
        snap = ms.snapshot()
        cur = dict(ORIG, model="sonnet", theme="light", extra=1)
        self.put(cur)
        self.assertTrue(ms.restore(snap)[0])
        got = self.get()
        self.assertEqual((got["model"], got["theme"], got["extra"]), ("fable", "light", 1))

    def test_no_change_means_no_write(self):
        self.put(ORIG)
        snap = ms.snapshot()
        with mock.patch.object(ms.os, "replace") as rep:
            self.assertEqual(ms.restore(snap), (True, ""))
        rep.assert_not_called()

    def test_file_mode_and_symlink_kept(self):
        real = os.path.join(self.dir.name, "real.json")
        with open(real, "w", encoding="utf-8") as f:
            f.write(dump(ORIG))
        os.chmod(real, 0o600)
        os.symlink(real, self.path)
        snap = ms.snapshot()
        with open(real, "w", encoding="utf-8") as f:
            f.write(dump(dict(ORIG, model="opus")))
        self.assertTrue(ms.restore(snap)[0])
        self.assertTrue(os.path.islink(self.path))
        self.assertEqual(stat.S_IMODE(os.stat(real).st_mode), 0o600)
        self.assertEqual(json.loads(slurp(real))["model"], "fable")

    def test_no_leftover_temp_files(self):
        self.put(ORIG)
        snap = ms.snapshot()
        self.put(dict(ORIG, model="opus"))
        ms.restore(snap)
        self.assertEqual(os.listdir(self.dir.name), ["settings.json"])


class TestMissingFile(Base):
    def test_file_absent_then_created_by_claude(self):
        snap = ms.snapshot()
        self.assertEqual(snap["exists"], False)
        self.put({"model": "sonnet", "modelSettings": {"claude-sonnet-5-5": {"effortLevel": "low"}}})
        self.assertTrue(ms.restore(snap)[0])
        self.assertFalse(os.path.exists(self.path))  # 原来没有文件，键清空后不留空壳

    def test_file_absent_created_with_other_keys_kept(self):
        snap = ms.snapshot()
        self.put({"model": "sonnet", "theme": "dark"})
        self.assertTrue(ms.restore(snap)[0])
        self.assertEqual(self.get(), {"theme": "dark"})

    def test_file_absent_and_still_absent(self):
        snap = ms.snapshot()
        self.assertEqual(ms.restore(snap), (True, ""))

    def test_file_removed_during_switch_not_recreated(self):
        self.put(ORIG)
        snap = ms.snapshot()
        os.remove(self.path)
        self.assertTrue(ms.restore(snap)[0])
        self.assertFalse(os.path.exists(self.path))


    def test_file_removed_just_before_writing_is_not_recreated(self):
        os.rmdir(self.dir.name)
        with self.assertRaises(FileNotFoundError):
            ms._write(self.path, ORIG)
        self.assertFalse(os.path.exists(self.dir.name))
        os.mkdir(self.dir.name)


class TestFailures(Base):
    def test_unparsable_file_snapshot_none(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertIsNone(ms.snapshot())

    def test_non_object_json_snapshot_none(self):
        with open(self.path, "w") as f:
            f.write("[1]")
        self.assertIsNone(ms.snapshot())

    def test_write_failure_reports_and_cleans_tmp(self):
        self.put(ORIG)
        snap = ms.snapshot()
        self.put(dict(ORIG, model="opus"))
        with mock.patch.object(ms.os, "replace", side_effect=OSError("disk full")):
            ok, msg = ms.restore(snap)
        self.assertFalse(ok)
        self.assertIn("disk full", msg)
        self.assertEqual(os.listdir(self.dir.name), ["settings.json"])
        self.assertEqual(self.get()["model"], "opus")  # 没写成就保持现状，不留半截文件

    def test_current_file_garbled_reports(self):
        self.put(ORIG)
        snap = ms.snapshot()
        with open(self.path, "w") as f:
            f.write("{oops")
        ok, msg = ms.restore(snap)
        self.assertFalse(ok)
        self.assertTrue(msg)


class TestSerial(Base):
    def test_hold_serialises_and_times_out(self):
        order = []

        def worker(tag):
            with mms.hold(5) as got:
                order.append((tag, "in", got))
                threading.Event().wait(0.15)
                order.append((tag, "out", got))

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        # 每个线程的 in/out 必须相邻（没有交叉）
        for i in range(0, 6, 2):
            self.assertEqual(order[i][0], order[i + 1][0])
            self.assertEqual((order[i][1], order[i + 1][1]), ("in", "out"))
        self.assertTrue(all(o[2] for o in order))

    def test_hold_timeout_gives_false(self):
        with mms.hold(1) as a:
            self.assertTrue(a)
            with mms.hold(0.05) as b:
                self.assertFalse(b)


if __name__ == "__main__":
    unittest.main()
