"""CLI 提醒：时间、会话关联及持久化；全部写入隔离临时目录。"""
import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import tower_plugins.remind.mirror_remind_store as store
import tower_remind as cli

NOW = dt.datetime(2026, 10, 23, 10, 15).timestamp()
PANE = {"id": "w1:p5", "name": "#5 客户跟进", "task": 5}


class TestTime(unittest.TestCase):
    def test_supported_forms(self):
        cases = {"30m": NOW + 1800, "1h": NOW + 3600,
                 "2h30m": NOW + 9000, "17:30": dt.datetime(2026, 10, 23, 17, 30).timestamp(),
                 "明早9点": dt.datetime(2026, 10, 24, 9).timestamp(),
                 "tomorrow 09:00": dt.datetime(2026, 10, 24, 9).timestamp(),
                 "10-24 09:00": dt.datetime(2026, 10, 24, 9).timestamp()}
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(cli.parse_time(value, NOW), expected)

    def test_elapsed_clock_rolls_to_tomorrow(self):
        self.assertEqual(cli.parse_time("09:00", NOW), dt.datetime(2026, 10, 24, 9).timestamp())
        self.assertEqual(cli.parse_time("10:15", NOW), dt.datetime(2026, 10, 24, 10, 15).timestamp())

    def test_elapsed_date_and_year_boundary(self):
        self.assertEqual(cli.parse_time("10-22 09:00", NOW), dt.datetime(2027, 10, 22, 9).timestamp())
        dec = dt.datetime(2026, 12, 31, 23).timestamp()
        self.assertEqual(cli.parse_time("01-01 09:00", dec), dt.datetime(2027, 1, 1, 9).timestamp())

    def test_leap_day_can_be_next_year(self):
        now = dt.datetime(2027, 12, 31, 10).timestamp()
        self.assertEqual(cli.parse_time("02-29 09:00", now), dt.datetime(2028, 2, 29, 9).timestamp())

    def test_invalid_or_out_of_range_time(self):
        for value in ("", "later", "0m", "0h0m", "-1h", "1.5h", "24:00", "12:60",
                      "明早25点", "tomorrow 25:00", "02-30 09:00", "13-01 09:00", "8785h"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cli.parse_time(value, NOW)


class TestCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.todo = Path(tmp.name) / "todo.md"
        self.state = Path(tmp.name) / "state.json"
        env = {"TOWER_TODO_FILE": str(self.todo), "TOWER_REMIND_STATE": str(self.state),
               "HERDR_PANE_ID": PANE["id"]}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        store.clear_cache()
        self.addCleanup(store.clear_cache)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args), now=NOW)
        return code, out.getvalue(), err.getvalue()

    def test_create_reuses_pane_lookup_and_store_without_server(self):
        with mock.patch.object(cli.api, "_pane", return_value=PANE) as pane, \
                mock.patch.object(store, "create", wraps=store.create) as create:
            code, out, err = self.run_cli("1h", "客户没回就跟进")
        self.assertEqual((code, err), (0, ""))
        pane.assert_called_once_with(PANE["id"])
        create.assert_called_once_with("客户没回就跟进", NOW + 3600, PANE, now=NOW)
        self.assertEqual(out, "已设：10-23 11:15 提醒「客户没回就跟进」，挂 #5 会话；Tower 待办页可改\n")
        self.assertIn("- [ ] 客户没回就跟进 ⏰ 10-23 11:15 · #5", self.todo.read_text())
        record = json.loads(self.state.read_text())[0]
        self.assertEqual((record["pane"], record["name"]), (PANE["id"], PANE["name"]))
        store.clear_cache()
        self.assertEqual(store.refresh(NOW)[0]["id"], record["id"])

    def test_no_pane_overrides_environment(self):
        with mock.patch.object(cli.api, "_pane") as pane:
            code, out, err = self.run_cli("30m", "喝水", "--no-pane")
        self.assertEqual((code, err), (0, ""))
        pane.assert_not_called()
        self.assertIn("不挂会话", out)
        row = store.refresh(NOW)[0]
        self.assertEqual((row["pane"], row["task"]), ("", None))

    def test_missing_environment_creates_unattached_reminder(self):
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": ""}):
            code, out, err = self.run_cli("1h", "休息")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("不挂会话", out)
        self.assertEqual(store.refresh(NOW)[0]["pane"], "")

    def test_unknown_or_malformed_pane_does_not_write(self):
        for pid in ("w1:p5", "bad-pane"):
            with self.subTest(pid=pid), mock.patch.dict(os.environ, {"HERDR_PANE_ID": pid}), \
                    mock.patch.object(cli.api, "_pane", return_value=None):
                code, out, err = self.run_cli("1h", "休息")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("--no-pane", err)
                self.assertFalse(self.todo.exists())

    def test_named_pane_without_task(self):
        pane = {"id": "w1:p5", "name": "个人项目", "task": None}
        with mock.patch.object(cli.api, "_pane", return_value=pane):
            code, out, _ = self.run_cli("1h", "喝水")
        self.assertEqual(code, 0)
        self.assertIn("挂 个人项目 会话", out)

    def test_list_includes_acknowledged_but_excludes_completed(self):
        active = store.create("未完成", NOW - 60, now=NOW)
        done = store.create("已完成", NOW + 120, now=NOW)
        store.apply("ack", active["id"], now=NOW)
        store.apply("done", done["id"], now=NOW)
        code, out, err = self.run_cli("list")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(active["id"], out)
        self.assertIn("10-23 10:14", out)
        self.assertIn("未完成", out)
        self.assertNotIn("已完成", out)

    def test_cancel_deletes_only_selected_reminder_and_handles_unknown_id(self):
        first = store.create("取消我", NOW + 60, now=NOW)
        other = store.create("保留我", NOW + 120, now=NOW)
        code, out, err = self.run_cli("cancel", first["id"])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("已取消", out)
        self.assertEqual([r["id"] for r in store.refresh(NOW)], [other["id"]])
        self.assertEqual(self.run_cli("cancel", first["id"])[0], 1)

    def test_empty_list_and_invalid_note_do_not_create(self):
        self.assertIn("没有未完成提醒", self.run_cli("list")[1])
        for note in (" ", "x" * 501):
            with self.subTest(note=note):
                code, out, err = self.run_cli("1h", note, "--no-pane")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("备注", err)
        self.assertFalse(self.todo.exists())

    def test_invalid_time_returns_readable_error_without_writing(self):
        code, out, err = self.run_cli("02-30 09:00", "跟进", "--no-pane")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("时间", err)
        self.assertFalse(self.todo.exists())

    def test_missing_note_cancel_id_and_extra_list_arguments(self):
        for args in (("1h",), ("cancel",), ("list", "extra")):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args)[0], 1)
        self.assertFalse(self.todo.exists())

    def test_script_entry_point_uses_temporary_files(self):
        result = subprocess.run([sys.executable, str(SCRIPTS / "tower_remind.py"),
                                 "30m", "入口验证", "--no-pane"],
                                text=True, capture_output=True, env=os.environ.copy())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("已设：", result.stdout)
        self.assertIn("入口验证", self.todo.read_text())
        self.assertTrue(self.state.exists())


if __name__ == "__main__":
    unittest.main()
