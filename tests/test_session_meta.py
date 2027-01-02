"""核心会话元信息（session_meta）：从旧台账迁移名字/标急/分组，核心独立读写，台账关掉后照常。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.web.core import mirror_plugins, session_meta


class SessionMetaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.meta_file = self.tmp / "session-meta.json"
        self.tasks_file = self.tmp / "tasks.json"
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_SESSION_META_FILE": str(self.meta_file),
            "TOWER_TASKS_FILE": str(self.tasks_file),
        }))
        session_meta.reset()
        self.addCleanup(session_meta.reset)

    def test_migrates_open_tasks_once_and_ignores_closed(self):
        self.tasks_file.write_text(json.dumps({"tasks": [
            {"id": "7", "title": "修登录", "pane": "w1:p1", "session": "s1", "quadrant": "q1", "hub": "work", "state": "open"},
            {"id": "A", "title": "个人整理", "pane": "w1:p2", "session": "s2", "quadrant": "q4", "space": "w3R", "state": "open"},
            {"id": "9", "title": "已关闭", "pane": "w1:p3", "session": "s3", "quadrant": "q1", "hub": "work", "state": "closed"},
        ]}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(session_meta.name_of("w1:p1"), "#7 修登录")
        self.assertEqual(session_meta.tag_of("w1:p1"), "urgent")
        self.assertEqual(session_meta.group_of("w1:p1"), "work")
        self.assertEqual(session_meta.tag_of("w1:p2"), "later")
        self.assertEqual(session_meta.group_of("w1:p2"), "personal")
        self.assertEqual(session_meta.name_of("w1:p3"), "")
        self.assertTrue(self.meta_file.is_file())
        # 即使删掉旧台账文件，核心数据照常可读
        self.tasks_file.unlink()
        session_meta.reset()
        self.assertEqual(session_meta.name_of("w1:p1"), "#7 修登录")
        self.assertEqual(session_meta.tag_of("w1:p1"), "urgent")
        self.assertEqual(session_meta.group_of("w1:p2"), "personal")

    def test_post_tag_works_without_ledger_and_syncs_when_hub_enabled(self):
        code, body = session_meta.post_tag({"pane": "w1:p9", "tag": "urgent"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(session_meta.tag_of("w1:p9"), "urgent")

        with mock.patch.object(mirror_plugins, "ask", return_value=(200, '{"ok": true}')) as ask:
            code, _ = session_meta.post_tag({"pane": "w1:p9", "tag": "later", "id": "7", "created": "2026-01-01"})
        self.assertEqual(code, 200)
        ask.assert_called_once()
        self.assertEqual(session_meta.tag_of("w1:p9"), "later")

    def test_post_tag_rejects_bad_input(self):
        for bad in (None, {}, {"pane": "", "tag": "urgent"}, {"pane": "w1:p1", "tag": "bad"}):
            code, body = session_meta.post_tag(bad)
            self.assertEqual(code, 400)
            self.assertFalse(json.loads(body)["ok"])

    def test_guard_blocks_writing_real_file_without_env_override(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_SESSION_META_FILE", None)
            os.environ.pop("TOWER_TASKS_FILE", None)
            session_meta.reset()
            with self.assertRaisesRegex(RuntimeError, "TOWER_SESSION_META_FILE"):
                session_meta.set_tag("w1:p99", "urgent")

    def test_clear_on_close_and_new_task_overwrites_same_pane(self):
        session_meta.sync_from_task({"id": "7", "title": "旧线", "pane": "w1:p1", "session": "s1", "quadrant": "q1", "hub": "work", "state": "running"})
        self.assertEqual((session_meta.name_of("w1:p1"), session_meta.tag_of("w1:p1"), session_meta.group_of("w1:p1")), ("#7 旧线", "urgent", "work"))
        # 关线清掉
        session_meta.sync_from_task({"id": "7", "title": "旧线", "pane": "w1:p1", "session": "s1", "quadrant": "q1", "hub": "work", "state": "closed"})
        self.assertEqual((session_meta.name_of("w1:p1"), session_meta.tag_of("w1:p1"), session_meta.group_of("w1:p1")), ("", "", ""))
        self.assertEqual(session_meta.get("", "s1"), {})
        # 同一窗口新登记的线读到新值
        session_meta.sync_from_task({"id": "A", "title": "新线", "pane": "w1:p1", "session": "s2", "quadrant": "q4", "hub": "personal", "state": "running"})
        self.assertEqual((session_meta.name_of("w1:p1"), session_meta.tag_of("w1:p1"), session_meta.group_of("w1:p1")), ("#A 新线", "later", "personal"))

    def test_cli_tasks_commands_sync_to_session_meta(self):
        import argparse
        from tower_plugins.hub.ledger import tasks as tasks_mod, tasks_commands
        self.tasks_file.write_text(json.dumps({
            "next_id": 2, "id_schema_version": 2,
            "tasks": [{"id": 1, "title": "原名", "pane": "w1:p5", "session": "s5", "quadrant": "q2", "hub": "work", "space": "w3J", "state": "running", "created": "2026-01-01T00:00", "updated": "2026-01-01T00:00"}],
        }, ensure_ascii=False), encoding="utf-8")
        with mock.patch.dict(os.environ, {"TOWER_PIN_CMD": "", "TOWER_TG_CHAT": ""}):
            tasks_commands.cmd_set(tasks_mod, argparse.Namespace(id=1, title="改名后", quadrant="q1"))
            self.assertEqual((session_meta.name_of("w1:p5"), session_meta.tag_of("w1:p5")), ("#1 改名后", "urgent"))
            tasks_commands.cmd_set(tasks_mod, argparse.Namespace(id=1, state="closed"))
            self.assertEqual(session_meta.get("w1:p5", "s5"), {})

    def test_post_meta_updates_name_tag_and_group_without_hub(self):
        code, body = session_meta.post_meta({"pane": "w1:p8", "name": "自定名", "tag": "urgent", "group": "personal"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual((session_meta.name_of("w1:p8"), session_meta.tag_of("w1:p8"), session_meta.group_of("w1:p8")), ("自定名", "urgent", "personal"))

    def test_renaming_a_ledger_line_keeps_one_number_and_its_group(self):
        ask = mock.Mock(return_value=(200, "{}"))
        with mock.patch.object(session_meta.plugins, "has", return_value=True), mock.patch.object(session_meta.plugins, "ask", ask):
            line = {"pane": "w1:p1", "id": "7", "created": "c"}
            self.assertEqual(session_meta.post_meta({**line, "name": "新名"})[0], 200)
            self.assertEqual(ask.call_args[0][1]["title"], "新名")
            self.assertEqual(session_meta.name_of("w1:p1"), "#7 新名")
            self.assertEqual(session_meta.post_meta({**line, "group": "personal"})[0], 409)
            self.assertEqual(session_meta.post_meta({**line, "name": " "})[0], 400)

    def test_file_follows_the_ledger_when_only_that_is_moved(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("TOWER_SESSION_META_FILE")
            self.assertEqual(session_meta.path(), self.tmp / "session-meta.json")

    def test_parking_redirects_only_while_the_ledger_page_is_there(self):
        import tests.test_mirror_server  # noqa: F401 先把脚本目录放进搜索路径
        from tower_plugins.parking import web
        handler = mock.Mock(path="/parking")
        with mock.patch.object(web.mirror_plugins, "on", return_value=True):
            web.get_parking(handler, "/parking", "tok")
        self.assertEqual(handler.reply.call_args[0][0], 302)
        self.assertEqual(handler.reply.call_args[0][3], [("Location", "/ledger?view=parked")])
        for gone in (mock.patch.object(web.mirror_plugins, "on", return_value=False),
                     mock.patch.object(web.mirror_plugins, "route", return_value=None)):
            with gone, mock.patch.object(web.api, "get_list", return_value=(200, "parked-page")) as page:
                self.assertEqual(web.get_parking(handler, "/parking", "tok"), (200, "parked-page"))
            page.assert_called_once_with(handler, "tok")


if __name__ == "__main__":
    unittest.main()
