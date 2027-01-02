"""工作7与个人G共享看板时的消费者回归；外部动作全部mock。"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import hub_board
import hub_done
import tower_app.features.web.home.mirror_links as links
import tower_app.features.web.home.mirror_list as listing
import tower_app.features.web.home.mirror_palette as palette
import tower_plugins.remind.mirror_remind_api as reminders
import tower_plugins.remind.mirror_remind_store as store
import tower_app.features.web.chat.mirror_sessions as sessions
import tg_reply_guard as guard


class ConsumerIdsTest(unittest.TestCase):
    def test_numeric_then_excel_sort_in_sidebar_and_tg_board(self):
        values = ["AA", 10, "Z", 7, "G"]
        panes = [dict(name=f"#{v} 测试", status="空闲") for v in values]
        self.assertEqual([p["name"] for p in sorted(panes, key=listing._key)],
                         ["#7 测试", "#10 测试", "#G 测试", "#Z 测试", "#AA 测试"])
        rendered = hub_board.render([dict(id=v, title="测试") for v in values])
        self.assertEqual([line.split()[0] for line in rendered.splitlines()],
                         [r"\#7", r"\#10", r"\#G", r"\#Z", r"\#AA"])

    def test_reminder_letter_suffix_and_fallback_pane_identity(self):
        now = dt.datetime(2026, 10, 23, 10).timestamp()
        self.assertEqual(store.parse("提醒 ⏰ 10-23 10:01 · #G", now)["task"], "G")
        self.assertEqual(store.parse("提醒 ⏰ 10-23 10:01 · #7", now)["task"], 7)
        pane = dict(id="w1:pG", name="#AA 个人")
        with mock.patch.object(sessions, "sessions", return_value=[("个人", [pane])]), \
                mock.patch.object(links, "_line", return_value=None):
            self.assertEqual(reminders._pane(pane["id"])["task"], "AA")

    def test_invalid_reminder_number_does_not_crash_todo_parser(self):
        now = dt.datetime(2026, 10, 23, 10).timestamp()
        self.assertIsNone(store.parse("提醒 ⏰ 10-23 10:01 · #0", now))

    def test_reused_letter_completion_targets_live_task(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tasks.json"
            path.write_text(json.dumps(dict(tasks=[
                dict(id="G", hub="personal", state="closed", title="旧任务"),
                dict(id="G", hub="personal", state="running", title="当前任务")
            ])))
            with mock.patch.dict(os.environ, {"TOWER_TASKS": str(path)}):
                self.assertEqual(hub_done.load_task("G")["title"], "当前任务")

    def test_palette_keeps_letter_identity_without_task_row(self):
        pane = dict(id="w1:pG", name="#G 个人", status="空闲", color="#000")
        with mock.patch.object(palette.sess, "sessions", return_value=[("个人", [pane])]), \
                mock.patch.object(palette.dix, "by_pane", return_value={}), \
                mock.patch.object(palette, "_recent", return_value=0):
            self.assertEqual(palette.feed()[0]["id"], "G")

    def test_tg_letter_title_is_checked_instead_of_silently_ignored(self):
        with mock.patch.object(guard, "_lookup_task", return_value=dict(id="G", title="原标题")) as lookup:
            self.assertIsNone(guard._check_title("#G 原标题"))
            self.assertIsNotNone(guard._check_title("#G 编造标题"))
            self.assertEqual(lookup.call_args[0], ("G",))


class DocIdentityTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.handoff = self.repo / ".local/handoff"
        self.handoff.mkdir(parents=True)
        self.tasks = self.repo / "tasks.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(self.tasks)}))
        self.work = dict(id=7, hub="work", pane="w1:p7", title="工作任务", repo=str(self.repo),
                         state="running", created="2026-10-22T12:00")
        self.personal = dict(id="G", hub="personal", pane="w1:pG", title="个人任务", repo=str(self.repo),
                             state="running", created="2026-10-22T12:00")
        old = dict(self.personal, id=7, state="closed", title="旧个人任务",
                   created="2026-10-20T12:00", updated="2026-10-20T13:00")
        self.tasks.write_text(json.dumps(dict(tasks=[old, self.work, self.personal])))

    def page(self, name, when):
        path = self.handoff / name
        path.write_text(f"<title>{path.stem}</title>")
        stamp = dt.datetime.fromisoformat(when).timestamp()
        os.utime(path, (stamp, stamp))
        return str(path)

    def test_doc_backlink_keeps_work7_and_personalG_separate(self):
        work = self.page("#7 工作任务.html", "2026-10-22T13:00")
        personal = self.page("#G 个人任务.html", "2026-10-22T13:00")
        with mock.patch("tower_app.features.web.home.stage_bar.recent_doc", return_value=True):
            self.assertEqual(links.chat_url(personal), "/s/w1%3ApG")
            self.assertEqual(links.chat_url(work), "/s/w1%3Ap7")

    def test_old_personal_numeric_doc_does_not_link_new_work_line(self):
        old = self.page("#7 旧个人任务.html", "2026-10-20T12:30")
        with mock.patch("tower_app.features.web.home.stage_bar.recent_doc", return_value=True):
            self.assertIsNone(links.chat_url(old))
