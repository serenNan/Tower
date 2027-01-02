"""提醒文件只碰临时目录；校验字节保留、外部编辑、年份、并发及持久状态。"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.remind.mirror_remind_store as store
import tower_plugins.todo.mirror_backlog as backlog

NOW = dt.datetime(2026, 10, 23, 10).timestamp()


class Env(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Path(tmp.name) / "todo.md"
        p = mock.patch.dict(os.environ, {"TOWER_TODO_FILE": str(self.f)})
        p.start()
        self.addCleanup(p.stop)

    def create(self, text="喝水", at=NOW + 60):
        return store.create(text, at, {"id": "w1:p1", "name": "#7 测试", "task": 7}, now=NOW)


class TestStore(Env):
    def test_create_done_preserves_unrelated_bytes(self):
        raw = "# 手写\r\n\r\n- [ ] 不动  \r\n末行无换行".encode()
        self.f.write_bytes(raw)
        item = self.create()
        self.assertIn("⏰ 10-23 10:01 · #7", self.f.read_text())
        self.assertTrue(self.f.read_bytes().startswith(raw + b"\n"))
        self.assertTrue(store.apply("done", item["id"], now=NOW + 70))
        self.assertTrue(self.f.read_bytes().startswith(raw + b"\n"))
        self.assertIn("- [x] 喝水", self.f.read_text())
        self.assertEqual(store.refresh(NOW + 70), [])

    def test_ack_snooze_stable_id_and_restart(self):
        item = self.create()
        self.assertTrue(store.refresh(NOW + 61)[0]["due"])
        self.assertTrue(store.apply("ack", item["id"], now=NOW + 61))
        self.assertFalse(store.refresh(NOW + 62)[0]["due"])
        self.assertTrue(store.apply("snooze", item["id"], now=NOW + 70))
        later = store.refresh(NOW + 70)[0]
        self.assertEqual(later["id"], item["id"])
        self.assertEqual(later["at"], NOW + 670)
        store.clear_cache()
        again = store.refresh(NOW + 71)[0]
        self.assertEqual(again["id"], item["id"])
        self.assertEqual(again["created"], NOW)

    def test_cache_external_edit_and_ordinary_alarm_text(self):
        self.create()
        store.refresh(NOW)
        with mock.patch.object(Path, "read_bytes", wraps=Path.read_bytes) as read:
            store.refresh(NOW)
            self.assertEqual(read.call_count, 0)
        self.f.write_text("- [ ] 文案 ⏰ 不是时间\n- [ ] 非法 ⏰ 02-30 10:00\n- [ ] 新的 ⏰ 10-23 11:00\n")
        rows = store.refresh(NOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "新的")
        self.assertIsNone(store.parse("文案 ⏰ 不是时间", NOW))
        self.assertIsNone(store.parse("非法 ⏰ 02-30 10:00", NOW))

    def test_unchanged_file_does_not_repeat_row_or_time_parsing(self):
        self.create()
        store.refresh(NOW)
        with mock.patch.object(store, "ROW", wraps=store.ROW) as row, mock.patch.object(store.dt, "datetime", wraps=dt.datetime) as clock:
            store.refresh(NOW + 1)
            store.refresh(NOW + 2)
        row.fullmatch.assert_not_called()
        clock.assert_not_called()

    def test_year_boundary_and_leap_date(self):
        dec = dt.datetime(2026, 12, 31, 23).timestamp()
        jan = dt.datetime(2027, 1, 1, 1).timestamp()
        self.assertEqual(dt.datetime.fromtimestamp(store.parse("跨年 ⏰ 01-01 09:00", dec)["at"]).year, 2027)
        self.assertEqual(dt.datetime.fromtimestamp(store.parse("过期 ⏰ 12-31 09:00", jan)["at"]).year, 2026)
        self.assertIsNone(store.parse("非法 ⏰ 13-01 10:00", NOW))

    def test_cas_edit_attach_cancel_and_other_bytes(self):
        self.f.write_bytes("说明\r\n- [ ] 旧文字  \r\n- [x] 完了\r\n".encode())
        self.assertFalse(store.edit_todo(0, "错了", "新", NOW + 60, ""))
        self.assertTrue(store.edit_todo(0, "旧文字  ", "新", NOW + 60, ""))
        self.assertTrue(self.f.read_bytes().startswith("说明\r\n- [ ] 新 ⏰".encode()))
        self.assertTrue(self.f.read_bytes().endswith("\r\n- [x] 完了\r\n".encode()))
        old = backlog.items()[0][2]
        self.assertTrue(store.edit_todo(0, old, "保留", "", ""))
        self.assertEqual(store.refresh(NOW), [])
        self.assertIn("- [ ] 保留\r\n".encode(), self.f.read_bytes())

    def test_parallel_creates_and_done_snooze_race(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda n: self.create(str(n)), range(10)))
        rows = store.refresh(NOW + 61)
        self.assertEqual(len(rows), 10)
        self.assertEqual(len({x["id"] for x in rows}), 10)
        rid = rows[0]["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda op: store.apply(op, rid, now=NOW + 70), ("done", "snooze")))
        self.assertNotIn(rid, [x["id"] for x in store.refresh(NOW + 1000)])

    def test_legacy_backlog_change_preserves_raw_bytes(self):
        self.f.write_bytes("#说明\r\n- [ ] 甲\r\n后面  ".encode())
        self.assertTrue(backlog.change("done", 0, "甲"))
        self.assertEqual(self.f.read_bytes(), "#说明\r\n- [x] 甲\r\n后面  ".encode())

    def test_attached_future_year_keeps_explicit_timestamp(self):
        self.f.write_text("- [ ] 普通待办\n")
        future = dt.datetime(2027, 9, 1, 9).timestamp()
        self.assertTrue(store.edit_todo(0, "普通待办", "普通待办", future))
        self.assertEqual(store.refresh(NOW)[0]["at"], future)
        self.assertFalse(store.refresh(NOW)[0]["due"])
        self.f.write_text("- [ ] 普通待办 ⏰ 10-24 09:00\n")
        self.assertEqual(store.refresh(NOW)[0]["at"], dt.datetime(2026, 10, 24, 9).timestamp())

    def test_future_year_todo_details_keep_full_time_and_session(self):
        future = dt.datetime(2027, 9, 1, 9).timestamp()
        item = self.create(at=future)
        raw = backlog.items()[0][2]
        with mock.patch.object(store.time, "time", return_value=NOW):
            detail = store.details(raw)
            import tower_plugins.todo.mirror_backlog_ui as mirror_backlog_ui
            markup = mirror_backlog_ui._li(0, False, raw)
        self.assertEqual(detail["at"], future)
        self.assertEqual(detail["id"], item["id"])
        self.assertEqual(detail["pane"], "w1:p1")
        self.assertIn(f'data-at="{future}"', markup)
        self.assertIn('/s/w1%3Ap1', markup)

    def test_notification_marker_is_occurrence_scoped(self):
        item = self.create()
        self.assertTrue(store.mark_notified(item["id"], item["at"], NOW + 61))
        self.assertTrue(store.refresh(NOW + 62)[0]["notified"])
        self.assertTrue(store.apply("snooze", item["id"], now=NOW + 70))
        self.assertFalse(store.mark_notified(item["id"], item["at"], NOW + 72))
        self.assertFalse(store.refresh(NOW + 1000)[0]["notified"])

    def test_stale_notification_cannot_ack_snoozed_occurrence(self):
        item = self.create()
        store.apply("snooze", item["id"], now=NOW + 70)
        self.assertFalse(store.apply("ack", item["id"], now=NOW + 71))
        self.assertFalse(store.apply("ack", item["id"], at=item["at"], now=NOW + 1000))
        self.assertTrue(store.refresh(NOW + 1000)[0]["due"])

    def test_invalid_todo_edit_is_rejected_without_writing(self):
        self.f.write_text("- [ ] 普通\n")
        for value in ("invalid", "2026-99-99T00:00", float("nan"), True):
            self.assertFalse(store.edit_todo(0, "普通", "更新", value))
        self.assertEqual(self.f.read_text(), "- [ ] 普通\n")


if __name__ == "__main__":
    unittest.main()
