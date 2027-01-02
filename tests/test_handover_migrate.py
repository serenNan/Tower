"""一键接管的迁移：全部位置与状态**原地**继承，每一步幂等、失败即停、绝不重建身份。

核的事：置顶保位次、分档按会话 id 连修改时间一起继承、Bark 开关原地改键、提醒只换 pane、
父子关系双向换指针、台账只动 pane/session（编号/创建时刻/stages 不变）、无编号线不写台账、
总管才写 hub-pending、迁移顺序固定、前一步成功后才落 done 标记。
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.handover.handover_migrate as migrate
import tower_plugins.handover.handover_store as store
import tower_plugins.notify.mirror_bark_store as notifications

OLD, NEW = "w3J:p1", "w3J:p9"
OLD_SID, NEW_SID = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
TASK_CREATED = "2026-11-01T09:00:00"


class Env(unittest.TestCase):
    """所有落盘位置都指进临时目录；迁移步骤不碰真实 .local 与真实台账。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.tasks = self.tmp / "tasks.json"
        self.tasks.write_text(json.dumps({"version": 1, "id_schema_version": 2, "next_id": 9, "tasks": [
            {"id": 7, "title": "货代规则修复", "state": "running", "hub": "work", "space": "w3J",
             "cat": "fix", "pane": OLD, "session": OLD_SID, "runtime": "claude",
             "created": TASK_CREATED, "updated": TASK_CREATED, "quadrant": "q1",
             "stages": [{"stage": "开线", "at": TASK_CREATED}]}]}), encoding="utf-8")
        env = {"TOWER_TASKS_FILE": str(self.tasks),
               "TOWER_MIRROR_PINS": str(self.tmp / "pins.json"),
               "TOWER_BOARD_STATUS_DIR": str(self.tmp / "board-status"),
               "TOWER_GOALS_DIR": str(self.tmp / "goals"),
               "TOWER_BARK_PANES": str(self.tmp / "bark-panes.json"),
               "TOWER_DESKTOP_PANES": str(self.tmp / "desktop-panes.json"),
               "TOWER_TODO_FILE": str(self.tmp / "待办事项.md"),
               "TOWER_REMIND_STATE": str(self.tmp / "待办事项.reminders.json"),
               "TOWER_AGENT_MESSAGES_DB": str(self.tmp / "agent-messages.sqlite3"),
               "TOWER_HUB_PENDING": str(self.tmp / "hub-pending.md"),
               "TOWER_HANDOVER_JOBS_DIR": str(self.tmp / "jobs"), "TOWER_SHARE_DB": str(self.tmp / "shares.sqlite3"),
               "TOWER_HANDOVER_DIR": str(self.tmp / "handover"),
               "TOWER_HANDOVER_LOG": str(self.tmp / "handover.log"),
               "TOWER_PIN_CMD": ""}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.hid = store.new_id()
        self.job = {"schema": store.SCHEMA, "id": self.hid, "state": store.MIGRATING,
                    "old_pane": OLD, "new_pane": NEW, "old_session": OLD_SID, "new_session": NEW_SID,
                    "generation": "gen1", "nonce": "n", "runtime": "claude",
                    "task": {"id": 7, "title": "货代规则修复", "is_hub": False}, "migrated": {}}
        store.write_job(self.hid, self.job)

    def ledger(self):
        return json.loads(self.tasks.read_text(encoding="utf-8"))["tasks"][0]

    def reload(self):
        self.job = store.read_job(self.hid)
        return self.job


class TestPins(Env):
    def test_replaces_in_place_and_keeps_position(self):
        pins = self.tmp / "pins.json"
        pins.write_text(json.dumps(["w3J:p0", OLD, "w3J:p5"]), encoding="utf-8")
        self.assertEqual(migrate.move_pins(self.job)["ok"], True)
        self.assertEqual(json.loads(pins.read_text()), ["w3J:p0", NEW, "w3J:p5"])

    def test_not_pinned_stays_unpinned(self):
        pins = self.tmp / "pins.json"
        pins.write_text(json.dumps(["w3J:p0"]), encoding="utf-8")
        migrate.move_pins(self.job)
        self.assertEqual(json.loads(pins.read_text()), ["w3J:p0"])


class TestBoardStatus(Env):
    def test_copies_bytes_and_mtime(self):
        base = self.tmp / "board-status"
        base.mkdir()
        src = base / f"{OLD_SID}.json"
        src.write_text('{"pin": "high", "done": true}', encoding="utf-8")
        os.utime(src, (1_700_000_000, 1_700_000_000))
        self.assertEqual(migrate.move_board_status(self.job)["ok"], True)
        dst = base / f"{NEW_SID}.json"
        self.assertEqual(dst.read_text(encoding="utf-8"), src.read_text(encoding="utf-8"))
        self.assertEqual(int(dst.stat().st_mtime), 1_700_000_000)  # 看板排序不变

    def test_missing_source_is_not_a_failure(self):
        self.assertEqual(migrate.move_board_status(self.job), {"ok": True, "missing": True})

    def test_second_run_does_not_clobber_target(self):
        base = self.tmp / "board-status"
        base.mkdir()
        (base / f"{OLD_SID}.json").write_text('{"old": 1}', encoding="utf-8")
        (base / f"{NEW_SID}.json").write_text('{"new": 1}', encoding="utf-8")
        self.assertEqual(migrate.move_board_status(self.job), {"ok": True, "already": True})
        self.assertEqual((base / f"{NEW_SID}.json").read_text(), '{"new": 1}')


class TestGoals(Env):
    def test_numberless_line_copies_goal_file(self):
        goals = self.tmp / "goals"
        goals.mkdir()
        (goals / f"{OLD_SID}.json").write_text('{"goals": [1]}', encoding="utf-8")
        job = dict(self.job, task={"id": None, "is_hub": False})
        self.assertEqual(migrate.move_goals(job)["ok"], True)
        self.assertEqual((goals / f"{NEW_SID}.json").read_text(), '{"goals": [1]}')

    def test_numbered_line_inherits_by_key(self):
        self.assertEqual(migrate.move_goals(self.job), {"ok": True, "not_applicable": True})


class TestBark(Env):
    def test_key_moves_and_stays_on(self):
        bark = self.tmp / "bark-panes.json"
        bark.write_text(json.dumps({OLD: True, "w3J:p2": True}), encoding="utf-8")
        self.assertEqual(migrate.move_bark(self.job)["ok"], True)
        self.assertEqual(json.loads(bark.read_text()), {NEW: True, "w3J:p2": True})
        self.assertEqual(migrate.move_bark(self.job)["ok"], True)  # 幂等

    def test_off_stays_off(self):
        bark = self.tmp / "bark-panes.json"
        bark.write_text(json.dumps({"w3J:p2": True}), encoding="utf-8")
        result = migrate.move_bark(self.job)
        self.assertTrue(result['ok'] and result['not_applicable'])
        self.assertEqual((result['bark'], result['desktop']), ('not_applicable', 'not_applicable'))
        self.assertNotIn(NEW, json.loads(bark.read_text()))

    def test_desktop_only(self):
        notifications.set_pane(OLD, False, 'desktop')
        result = migrate.move_bark(self.job)
        self.assertEqual(notifications.muted(), [NEW])
        self.assertEqual(notifications.enabled(), [])
        self.assertEqual((result['bark'], result['desktop']), ('not_applicable', 'moved'))

    def test_both_channels_clear_snapshots_and_retry(self):
        channels = (('bark', True, notifications.enabled), ('desktop', False, notifications.muted))
        with mock.patch.object(notifications, '_sig', return_value=(1, 1)):
            for channel, on, changed in channels:
                notifications.set_pane(OLD, on, channel)
                self.assertEqual(changed(), [OLD])
            result = migrate.move_bark(self.job)
            for channel, _, changed in channels:
                self.assertEqual(changed(), [NEW])
                self.assertEqual(result[channel], 'moved')
            retry = migrate.move_bark(self.job)
            self.assertEqual((retry['bark'], retry['desktop']), ('already', 'already'))

    def test_new_pane_already_present(self):
        notifications.set_pane(NEW, True)
        for pane in (OLD, NEW, 'w3J:p2'):
            notifications.set_pane(pane, False, 'desktop')
        result = migrate.move_bark(self.job)
        self.assertEqual(notifications.muted(), ['w3J:p2', NEW])
        self.assertEqual(notifications.enabled(), [NEW])
        self.assertEqual((result['bark'], result['desktop']), ('already', 'moved'))

    def test_resume_legacy_bark_step(self):
        store.update_job(self.hid, migrated={'bark': {'ok': True}})
        notifications.set_pane(OLD, False, 'desktop')
        result = migrate.migrate_all(self.hid, steps=('bark',))
        self.assertEqual(notifications.muted(), [NEW])
        self.assertEqual(result['bark']['desktop'], 'moved')

    def test_retry_after_desktop_write_failure(self):
        notifications.set_pane(OLD, True)
        notifications.set_pane(OLD, False, 'desktop')
        write = notifications.safe_save.write

        def fail_desktop(path, raw, **how):
            if path == notifications.path('desktop'):
                raise OSError('desktop unavailable')
            return write(path, raw, **how)

        with mock.patch.object(notifications.safe_save, 'write', side_effect=fail_desktop):
            with self.assertRaises(migrate.StepFailed):
                migrate.migrate_all(self.hid, steps=('bark',))
        self.assertEqual(notifications.enabled(), [NEW])
        self.assertEqual(notifications.muted(), [OLD])
        result = migrate.migrate_all(self.hid, steps=('bark',))['bark']
        self.assertEqual((result['bark'], result['desktop']), ('already', 'moved'))


class TestReminders(Env):
    def test_only_the_pane_field_moves(self):
        (self.tmp / "待办事项.md").write_text("# 待办\n- [ ] 回客户\n", encoding="utf-8")
        (self.tmp / "待办事项.reminders.json").write_text(json.dumps([
            {"id": "a", "text": "回客户 · #7", "pane": OLD, "at": "2026-11-13T10:00:00"},
            {"id": "b", "text": "另一条", "pane": "w3J:p2"}]), encoding="utf-8")
        self.assertEqual(migrate.move_reminders(self.job)["moved"], 1)
        meta = json.loads((self.tmp / "待办事项.reminders.json").read_text())
        self.assertEqual([r["pane"] for r in meta], [NEW, "w3J:p2"])
        self.assertEqual(meta[0]["text"], "回客户 · #7")  # 提醒内容一个字不改
        self.assertEqual((self.tmp / "待办事项.md").read_text(), "# 待办\n- [ ] 回客户\n")

    def test_no_reminders_is_zero(self):
        self.assertEqual(migrate.move_reminders(self.job)["moved"], 0)


def make_db(path):
    con = sqlite3.connect(str(path))
    con.executescript("""CREATE TABLE agent_parents (child_session TEXT PRIMARY KEY, parent_session TEXT NOT NULL,
         source TEXT NOT NULL, updated_at TEXT NOT NULL);
       CREATE TABLE agent_pane_parents (child_pane TEXT PRIMARY KEY, parent_session TEXT NOT NULL,
         child_anchor TEXT NOT NULL, parent_anchor TEXT NOT NULL, registered_by TEXT NOT NULL,
         updated_at TEXT NOT NULL, invalid_reason TEXT NOT NULL DEFAULT '');""")
    con.commit()
    con.close()


class TestParents(Env):
    def setUp(self):
        super().setUp()
        self.db = self.tmp / "agent-messages.sqlite3"
        make_db(self.db)
        p = mock.patch.object(migrate, "_live_anchors", return_value={"terminal_id": "t1"})
        p.start()
        self.addCleanup(p.stop)

    def rows(self, sql, params=()):
        con = sqlite3.connect(str(self.db))
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, params)]
        finally:
            con.close()

    def add_child(self, child, parent_session, child_anchor=None, parent_anchor=None):
        con = sqlite3.connect(str(self.db))
        with con:
            con.execute("INSERT INTO agent_pane_parents VALUES (?,?,?,?,?,?,?)",
                        (child, parent_session, json.dumps(child_anchor or {"pane": child}),
                         json.dumps(parent_anchor or {"pane": "w3J:pX"}), "msg", "2026-11-01T00:00:00", ""))
        con.close()

    def test_child_row_moves_to_new_pane(self):
        self.add_child(OLD, "parent-sess", {"pane": OLD, "session_id": OLD_SID})
        got = migrate.move_parents(self.job)
        self.assertEqual(got["child_pane"], 1)
        rows = self.rows("SELECT * FROM agent_pane_parents")
        self.assertEqual([r["child_pane"] for r in rows], [NEW])
        anchor = json.loads(rows[0]["child_anchor"])
        self.assertEqual((anchor["pane"], anchor["session_id"]), (NEW, NEW_SID))
        self.assertEqual(anchor["terminal_id"], "t1")  # herdr 现读到的生命周期字段覆盖旧值

    def test_parent_side_pointers_follow(self):
        self.add_child("w3J:p7", "chat-sess", {"pane": "w3J:p7"}, {"pane": OLD, "session_id": OLD_SID})
        got = migrate.move_parents(self.job)
        self.assertEqual(got["parent_anchor"], 1)
        row = self.rows("SELECT * FROM agent_pane_parents")[0]
        self.assertEqual(json.loads(row["parent_anchor"])["pane"], NEW)

    def test_session_level_parents_follow(self):
        con = sqlite3.connect(str(self.db))
        with con:
            con.execute("INSERT INTO agent_parents VALUES (?,?,?,?)", (OLD_SID, "p", "msg", "t"))
        con.close()
        migrate.move_parents(self.job)
        self.assertEqual([r["child_session"] for r in self.rows("SELECT * FROM agent_parents")], [NEW_SID])

    def test_no_db_is_not_a_failure(self):
        self.db.unlink()
        self.assertEqual(migrate.move_parents(self.job), {"ok": True, "missing": True})

    def test_existing_registration_for_new_pane_wins(self):
        self.add_child(OLD, "p")
        self.add_child(NEW, "p")
        self.assertEqual(migrate.move_parents(self.job)["child_pane"], 1)
        self.assertEqual([r["child_pane"] for r in self.rows("SELECT * FROM agent_pane_parents")], [NEW])


class TestLedger(Env):
    def test_rebind_only_touches_pane_session_runtime(self):
        self.assertEqual(migrate.rebind_ledger(self.job)["ok"], True)
        task = self.ledger()
        self.assertEqual((task["pane"], task["session"]), (NEW, NEW_SID))
        self.assertEqual((task["id"], task["created"], task["quadrant"]), (7, TASK_CREATED, "q1"))
        self.assertEqual(task["stages"][0], {"stage": "开线", "at": TASK_CREATED})
        self.assertEqual(task["stages"][-1]["stage"], "接管")

    def test_second_rebind_is_idempotent(self):
        migrate.rebind_ledger(self.job)
        once = self.ledger()
        self.assertEqual(migrate.rebind_ledger(self.job)["ok"], True)
        self.assertEqual(self.ledger(), once)  # 不追第二次「接管」流水

    def test_numberless_line_skips_the_ledger(self):
        job = dict(self.job, task={"id": None})
        before = self.tasks.read_text()
        self.assertEqual(migrate.rebind_ledger(job), {"ok": True, "not_applicable": True})
        self.assertEqual(self.tasks.read_text(), before)

    def test_pane_taken_by_another_line_is_refused(self):
        data = json.loads(self.tasks.read_text())
        data["tasks"].append({"id": 8, "title": "别的线", "state": "running", "pane": NEW, "created": TASK_CREATED})
        self.tasks.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(migrate.StepFailed):
            migrate.rebind_ledger(self.job)
        self.assertEqual(self.ledger()["pane"], OLD)  # 原绑定一动不动


class TestHub(Env):
    def test_hub_line_notes_the_handover(self):
        pending = self.tmp / "hub-pending.md"
        pending.write_text("# 旧内容\n", encoding="utf-8")
        job = dict(self.job, task={"id": 7, "is_hub": True})
        self.assertEqual(migrate.note_hub(job)["ok"], True)
        text = pending.read_text(encoding="utf-8")
        self.assertIn(f"接管完成：旧窗口 {OLD} → 新窗口 {NEW}", text)
        self.assertTrue(text.endswith("# 旧内容\n"))  # 顶部插入，不覆盖原有内容
        self.assertIn(f"[handover:{self.hid[:8]}]", text)  # 幂等键就是接管标识

    def test_rerun_across_minutes_does_not_duplicate(self):
        """原来按「%H:%M 整行」查重：隔一分钟重跑就会多插一行，看板出现两条接管记录。"""
        pending = self.tmp / "hub-pending.md"
        pending.write_text("# 旧内容\n", encoding="utf-8")
        job = dict(self.job, task={"id": 7, "is_hub": True})
        with mock.patch.object(migrate.time, "strftime", lambda fmt: "09:00"):
            migrate.note_hub(job)
        with mock.patch.object(migrate.time, "strftime", lambda fmt: "09:37"):
            self.assertEqual(migrate.note_hub(job), {"ok": True, "already": True})
        text = pending.read_text(encoding="utf-8")
        self.assertEqual(text.count("接管完成"), 1, text)
        self.assertIn("09:00", text)  # 保留首次那条的时间，不改写成第二次的

    def test_normal_line_writes_nothing(self):
        self.assertEqual(migrate.note_hub(self.job), {"ok": True, "not_applicable": True})
        self.assertFalse((self.tmp / "hub-pending.md").exists())


class TestBarkCacheReload(Env):
    """后台 handover_cli continue 会改 bark-panes.json：Web 进程必须立即看到，不能吃陈旧缓存。"""

    def test_external_write_is_picked_up(self):
        import tower_plugins.notify.mirror_bark_store as bark
        p = self.tmp / "bark-panes.json"
        p.write_text(json.dumps({OLD: True}), encoding="utf-8")
        self.assertEqual(bark.enabled(), [OLD])
        self.assertEqual(bark.enabled(), [OLD])  # 命中内存快照
        p.write_text(json.dumps({NEW: True}), encoding="utf-8")  # 别的进程（迁移）换了键
        os.utime(p, (1_800_000_000, 1_800_000_000))
        self.assertEqual(bark.enabled(), [NEW])

    def test_deleted_file_clears_the_snapshot(self):
        import tower_plugins.notify.mirror_bark_store as bark
        p = self.tmp / "bark-panes.json"
        p.write_text(json.dumps({OLD: True}), encoding="utf-8")
        self.assertEqual(bark.enabled(), [OLD])
        p.unlink()
        self.assertEqual(bark.enabled(), [])


class TestMigrateAll(Env):
    def spy_all(self, seen):
        """把每一步包一层记账，验证调用顺序与「已经 ok 的步骤不重跑」。"""
        wrapped = {name: (lambda n, f: lambda job: (seen.append(n), f(job))[1])(name, fn)
                   for name, fn in migrate.STEPS.items()}
        p = mock.patch.dict(migrate.STEPS, wrapped)
        p.start()
        self.addCleanup(p.stop)

    def test_runs_every_step_in_order_and_records_done(self):
        seen = []
        self.spy_all(seen)
        got = migrate.migrate_all(self.hid)
        self.assertEqual(seen, list(migrate._STEPS))
        self.assertEqual(set(got), set(migrate._STEPS))
        self.assertTrue(all(v["ok"] for v in got.values()))
        self.assertEqual(self.reload()["state"], store.MIGRATING)

    def test_failure_stops_the_chain_and_keeps_done_steps(self):
        seen = []
        self.spy_all(seen)
        boom = mock.Mock(side_effect=migrate.StepFailed("置顶文件写不了"))
        with mock.patch.dict(migrate.STEPS, {"bark": boom}):
            with self.assertRaises(migrate.StepFailed):
                migrate.migrate_all(self.hid, steps=("reminders", "bark", "pins"))
        boom.assert_called_once()
        self.assertEqual(seen, ["reminders"])  # 失败那一步之后一步都不跑
        migrated = self.reload()["migrated"]
        self.assertTrue(migrated["reminders"]["ok"])
        self.assertNotIn("pins", migrated)
        self.assertEqual(self.reload()["reason"], "置顶文件写不了")

    def test_rerun_skips_already_done_steps(self):
        migrate.migrate_all(self.hid, steps=("pins",))
        self.assertTrue(self.reload()["migrated"]["pins"]["ok"])
        spy = mock.Mock(side_effect=migrate.move_pins)
        with mock.patch.dict(migrate.STEPS, {"pins": spy}):
            migrate.migrate_all(self.hid, steps=("pins",))
        spy.assert_not_called()

    def test_unknown_step_name_is_ignored(self):
        got = migrate.migrate_all(self.hid, steps=("pins", "no-such-step"))
        self.assertEqual(set(got), {"pins"})


if __name__ == "__main__":
    unittest.main()
