"""已看快照 + 未读判定：在跑不算、选中不算、首次见到不算、修改时刻变大才算；未读行行尾蓝点、标题加粗、读屏带「未读」。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_list as listing


def pane(pid, **kw):
    p = dict(id=pid, sid=pid, name=f"#{pid} 任务", status="做完", color="#000",
             agent="claude", mt=100.0, ago="1m", sum="")
    p.update(kw)
    return p


class SeenTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TASKS_FILE": self.tmp + "/tasks.json",
            "TOWER_BOARD_STATUS_DIR": self.tmp,
            "TOWER_MIRROR_ROOTS": "{}",
            "TOWER_SESSION_SEEN": self.tmp + "/session_seen.json",
        }))


class TestSeenFile(SeenTestBase):
    def test_late_poll_cannot_move_seen_backwards(self):
        from tower_app.features.web.home import mirror_session_seen as seen
        seen.mark('chat', 200)
        seen.mark('chat', 100)
        self.assertEqual(seen.load()['chat'], 200)

    def test_maintenance_and_replayed_history_do_not_relight_dot(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        from tower_app.features.web.home import mirror_session_seen as seen
        path = Path(self.tmp) / 'history.jsonl'
        chat = pane('chat')
        groups = [('Tower', [chat])]
        def append(record, modified):
            with path.open('a') as stream:
                stream.write(json.dumps(record) + '\n')
            os.utime(path, (modified, modified))
            with mock.patch.object(mirror_sessions, 'transcript_path', return_value=str(path)):
                mirror_sessions._enrich(groups)
            self.assertEqual(chat['mt'], modified)
            return listing._unread_map(groups, '')

        old = {'type': 'assistant', 'uuid': 'before', 'timestamp': '2026-12-15T09:50:34.903Z',
               'message': {'content': [{'type': 'text', 'text': '完成'}]}}
        self.assertFalse(append(old, 1797867796))
        self.assertFalse(append({'type': 'file-history-snapshot'}, 1797903796))
        self.assertFalse(append({'type': 'api-request-route'}, 1797903797))
        self.assertFalse(append(old, 1797903798))
        fresh = dict(old, uuid='after', timestamp='2026-12-22T01:44:00.000Z')
        self.assertEqual(append(fresh, 1797903841), {'chat'})
        self.assertEqual(append(dict(old, uuid='replay'), 1797903842), {'chat'})
        self.assertEqual(append({'type': 'mode', 'data': 'x' * 140000}, 1797903843), {'chat'})
        seen.mark('chat', chat['mt'])
        self.assertFalse(append({'type': 'mode'}, 1797903844))

    def test_metadata_only_tail_is_not_a_new_message(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        path = Path(self.tmp) / 'metadata.jsonl'
        path.write_text('{"type":"permission-mode"}\n')
        chat = pane('quiet')
        with mock.patch.object(mirror_sessions, 'transcript_path', return_value=str(path)):
            mirror_sessions._enrich([('Tower', [chat])])
        self.assertFalse(listing.unread(chat, '', {'quiet': 100}))

    def test_missing_file_is_empty(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        self.assertEqual(seen.load(), {})

    def test_mark_then_load_roundtrip(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.mark("w1:p1", 123.5)
        seen.mark("w1:p2", 200)
        self.assertEqual(seen.load(), {"w1:p1": 123.5, "w1:p2": 200})
        self.assertTrue(Path(os.environ["TOWER_SESSION_SEEN"]).exists())

    def test_mark_keeps_other_entries_and_replaces_same(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.mark("a", 1.0)
        seen.mark("b", 2.0)
        seen.mark("a", 9.0)
        self.assertEqual(seen.load(), {"a": 9.0, "b": 2.0})

    def test_no_temp_files_left_behind(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.mark("a", 1.0)
        self.assertEqual([p.name for p in Path(self.tmp).iterdir() if p.name.endswith(".tmp")], [])

    def test_missing_mt_is_not_recorded(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.mark("a", None)
        self.assertEqual(seen.load(), {})

    def test_write_failure_is_silent(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        with mock.patch("tower_app.features.web.home.mirror_session_seen.open", side_effect=OSError):
            seen.mark("a", 1.0)  # 不能抛
        self.assertEqual(seen.load(), {})


class TestUnreadByState(SeenTestBase):
    """按侧栏已算好的状态判：run（含后台运行）在这档里 transcript 一直在变，不能刷未读。"""

    def check(self, state):
        return listing.unread(pane("w1:p1", mt=200.0), "", {"w1:p1": 100.0}, state)

    def test_stopped_states_can_be_unread(self):
        for state in ("idle", "you", "old"):
            with self.subTest(state=state):
                self.assertTrue(self.check(state))

    def test_running_and_background_are_not_unread(self):
        for state in ("run", "oth"):  # oth 是等别人；后台运行中走 run + line_bg，同样不算
            with self.subTest(state=state):
                self.assertFalse(self.check(state))

    def test_background_running_side_row_has_no_dot(self):
        p = pane("w1:p1", mt=200.0, line="run", line_bg="shell", line_label="后台运行中", color="var(--oth)")
        text = listing.side([("Tower", [p])], "", [])
        self.assertNotIn('class="uw"', text)
        self.assertNotIn('class="unread"', text)


class TestSeenSavedOnce(SeenTestBase):
    def test_first_sightings_saved_in_one_write(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        rows = [pane("w1:p1", mt=10.0), pane("w1:p2", mt=20.0), pane("w1:p3", mt=30.0)]
        with mock.patch.object(seen, "_write", wraps=seen._write) as spy:
            listing.side([("Tower", rows)], "", [])
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(seen.load(), {"w1:p1": 10.0, "w1:p2": 20.0, "w1:p3": 30.0})

    def test_nothing_to_record_skips_write(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.save({"w1:p1": 100.0})
        with mock.patch.object(seen, "_write", wraps=seen._write) as spy:
            listing.side([("Tower", [pane("w1:p1", mt=100.0)])], "", [])
        self.assertEqual(spy.call_count, 0)

    def test_interleaved_write_is_not_covered(self):
        """别的进程在我读完又与写入之间落了盘：我按锁内最新值改，不拿手头的旧快照整份覆盖。"""
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.save({"w1:other": 50.0})
        stale = seen.load()  # 我先读到旧值
        seen.save({**stale, "w1:elsewhere": 77.0})  # 别人随后写了新键
        seen.update(lambda d: d.__setitem__("w1:p1", 10.0))
        self.assertEqual(seen.load(), {"w1:other": 50.0, "w1:elsewhere": 77.0, "w1:p1": 10.0})

    def test_read_and_write_happen_inside_lock(self):
        """读改写都在 flock 里：否则两个渲染同时跑就会互相覆盖。"""
        import fcntl
        import tower_app.features.web.home.mirror_session_seen as seen
        held = {"flock": False, "load": [], "write": []}
        real_flock, real_load, real_write = fcntl.flock, seen.load, seen._write

        def flock(fd, op):
            held["flock"] = op == fcntl.LOCK_EX
            return real_flock(fd, op)

        with mock.patch.object(fcntl, "flock", flock), \
                mock.patch.object(seen, "load", side_effect=lambda: (held["load"].append(held["flock"]), real_load())[1]), \
                mock.patch.object(seen, "_write", side_effect=lambda v: (held["write"].append(held["flock"]), real_write(v))[1]):
            listing.side([("Tower", [pane("w1:p1", mt=10.0)])], "", [])
        self.assertEqual(held["load"], [True])
        self.assertEqual(held["write"], [True])

    def test_update_merges_and_trims(self):
        import tower_app.features.web.home.mirror_session_seen as seen
        seen.save({f"k{i}": float(i) for i in range(seen.KEEP + 5)})
        seen.update(lambda d: d.__setitem__("newest", 1e9))
        d = seen.load()
        self.assertEqual(len(d), seen.KEEP)
        self.assertEqual(d["newest"], 1e9)
        self.assertNotIn("k0", d)


class TestUnreadStaysUnreadByRule(SeenTestBase):
    def setUp(self):
        super().setUp()
        self.seen = {"w1:p1": 100.0}

    def check(self, p, selected="", seen=None):
        return listing.unread(p, selected, self.seen if seen is None else seen)

    def test_running_is_not_unread(self):
        self.assertFalse(self.check(pane("w1:p1", mt=200.0, status="在跑")))

    def test_selected_is_not_unread(self):
        self.assertFalse(self.check(pane("w1:p1", mt=200.0), selected="w1:p1"))

    def test_newer_content_is_unread(self):
        self.assertTrue(self.check(pane("w1:p1", mt=200.0)))

    def test_same_or_older_is_read(self):
        self.assertFalse(self.check(pane("w1:p1", mt=100.0)))
        self.assertFalse(self.check(pane("w1:p1", mt=50.0)))

    def test_no_mt_is_not_unread(self):
        self.assertFalse(self.check(pane("w1:p1", mt=None)))

    def test_first_sighting_marks_now_and_is_read(self):
        seen = {}
        self.assertFalse(self.check(pane("w1:p2", mt=300.0), seen=seen))
        self.assertEqual(seen.get("w1:p2"), 300.0)


class TestUnreadRender(SeenTestBase):
    def render(self, panes, selected="", pins=(), seen=None):
        if seen is not None:
            import tower_app.features.web.home.mirror_session_seen as s
            s.save(seen)
        return listing.side([("Tower", panes)], selected, list(pins))

    def test_unread_row_gets_blue_dot_and_bold(self):
        text = self.render([pane("w1:p1", mt=200.0, name="#1 新消息")], seen={"w1:p1": 100.0})
        row = text[text.index('<div class="pr', text.rindex('<div class="pr', 0, text.index('data-pid="w1:p1"'))):]
        row = row[:row.index("</div>")]
        self.assertIn('class="uw"', row)
        self.assertIn("未读", row)  # 读屏名称
        self.assertIn('class="unread"', row)  # 标题加粗走的钩子

    def test_css_uses_theme_token_and_bolds_title(self):
        from tower_app.features.web.chat.mirror_sessions_ui import CSS
        self.assertIn(".side a .uw{", CSS)
        uw_css = CSS[CSS.index(".side a .uw{"):][:260]
        self.assertIn("var(--done)", uw_css)
        self.assertIn("position:absolute", uw_css)
        self.assertIn(".side a:has(.row-bottom) .uw{", CSS)
        self.assertIn(".side a.unread .nm{font-weight:600}", CSS)

    def test_read_row_has_no_dot(self):
        text = self.render([pane("w1:p1", mt=200.0)], selected="w1:p1", seen={"w1:p1": 100.0})
        self.assertNotIn('class="uw"', text)


class TestStaleFoldUnread(unittest.TestCase):
    def test_stale_fold_rows_carry_marks(self):
        """旧会话折叠里的行也传 marks，未读照样出蓝点（不能因为收进折叠就丢掉未读）。"""
        old = dict(id="w1:p9", sid="w1:p9", name="#1 任务", status="做完", color="#000", agent="claude",
                   mt=200.0, ago="1m", sum="", parent_invalid="登记的一端已退出")
        states = {"w1:p9": "idle"}
        folded = listing._stale_fold([old], "", (), states, {"w1:p9"})
        self.assertIn('class="unread"', folded)
        self.assertIn('class="uw"', folded)
        self.assertNotIn('class="uw"', listing._stale_fold([old], "", (), states, set()))


class TestNoRowSummary(unittest.TestCase):
    """会话简介整块去掉：行上不带摘要属性，长按菜单不出简介。"""
    def test_row_has_no_summary_attrs(self):
        p = dict(id="w1:p1", sid="w1:p1", name="#1 任务", status="在跑", color="#000", agent="codex",
                 mt=1.0, ago="25 分钟前", sum="最近一句话")
        html = listing._row(p, "", (), {"w1:p1": "run"})
        for attr in ("data-sum=", "data-run=", "data-ago="):
            self.assertNotIn(attr, html)
        self.assertNotIn("最近一句话", html[html.index("<a "):])  # 搜索索引里照旧带摘要，行本身不露

    def test_longpress_menu_has_no_summary(self):
        from tower_app.features.web.home.mirror_ui_linetag import LT_JS, LT_CSS
        for token in ("LTSUM", "lt-sum", "dataset.sum"):
            self.assertNotIn(token, LT_JS + LT_CSS)

if __name__ == "__main__":
    unittest.main()
