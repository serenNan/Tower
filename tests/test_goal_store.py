"""goal_store：会话任务（大事清单）的存储、规则和 key 解析（台账线 id+created 优先，回落会话 id）。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.task_list import goal_store as gs


class GoalStoreBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tasks = Path(self.tmp.name) / "tasks.json"
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": str(Path(self.tmp.name) / "goals"),
                                      "TOWER_TASKS_FILE": str(self.tasks)})
        env.start()
        self.addCleanup(env.stop)

    def ledger(self, *tasks):
        self.tasks.write_text(json.dumps({"next_id": 99, "tasks": list(tasks)}), encoding="utf-8")


class StoreRulesTest(GoalStoreBase):
    def test_empty_read(self):
        got = gs.read("k1")
        self.assertEqual((got["goals"], got["main"]), ([], ""))

    def test_add_done_undo_remove_one_based(self):
        for t in ("A", "B", "C"):
            gs.add("k1", t)
        self.assertEqual(gs.done("k1", 2)["goals"][1]["done_at"][:2], "20")
        self.assertIsNone(gs.undo("k1", 2)["goals"][1]["done_at"])
        self.assertEqual([g["title"] for g in gs.remove("k1", 1)["goals"]], ["B", "C"])

    def test_doing_is_multi_cleared_by_done_and_undo(self):
        for t in ("A", "B", "C"):
            gs.add("k1", t)
        gs.doing("k1", 1)
        got = gs.doing("k1", 3)
        self.assertEqual([g["doing"] for g in got["goals"]], [True, False, True])  # 可同时多件
        got = gs.done("k1", 1)
        self.assertEqual([g["doing"] for g in got["goals"]], [False, False, True])
        self.assertTrue(got["goals"][0]["done_at"])
        got = gs.undo("k1", 1)
        self.assertEqual((got["goals"][0]["doing"], got["goals"][0]["done_at"]), (False, None))
        with self.assertRaises(ValueError):
            gs.doing("k1", 4)

    def test_waiting_clears_doing_and_is_cleared_by_doing_done_undo(self):
        for t in ("A", "B"):
            gs.add("k1", t)
        gs.doing("k1", 1)
        g = gs.waiting("k1", 1, "等客户回复")["goals"][0]
        self.assertEqual((g["waiting"], g["wait_note"], g["doing"]), (True, "等客户回复", False))
        g = gs.doing("k1", 1)["goals"][0]
        self.assertEqual((g["waiting"], g["wait_note"], g["doing"]), (False, "", True))
        self.assertTrue(gs.waiting("k1", 1)["goals"][0]["waiting"])  # 不带 note 也行
        self.assertEqual(gs.read("k1")["goals"][0]["wait_note"], "")
        self.assertFalse(gs.done("k1", 1)["goals"][0]["waiting"])
        gs.waiting("k1", 2, "x" * 100)
        self.assertEqual(len(gs.read("k1")["goals"][1]["wait_note"]), gs.NOTE_CUT)
        self.assertFalse(gs.undo("k1", 2)["goals"][1]["waiting"])
        with self.assertRaises(ValueError):
            gs.waiting("k1", 1)  # 已完成的不能等
        with self.assertRaises(ValueError):
            gs.waiting("k1", 5)

    def test_waiting_records_who_and_clears_it_with_the_wait(self):
        for t in ("A", "B"):
            gs.add("k1", t)
        self.assertEqual(gs.waiting("k1", 1, "看效果图", "user")["goals"][0]["wait_who"], "user")
        self.assertEqual(gs.read("k1")["goals"][0]["wait_who"], "user")
        self.assertEqual(gs.waiting("k1", 1, "", "other")["goals"][0]["wait_who"], "other")
        self.assertEqual(gs.waiting("k1", 1, "没说等谁")["goals"][0]["wait_who"], "")  # 不沿用上一次的
        for clear in (gs.doing, gs.undo, gs.done):
            gs.waiting("k1", 2, "", "user")
            self.assertEqual(clear("k1", 2)["goals"][1]["wait_who"], "")
        with self.assertRaisesRegex(ValueError, "who"):
            gs.waiting("k1", 1, "", "客户")

    def test_who_decides_over_note(self):
        self.assertTrue(gs.waits_on_user({"waiting": True, "wait_who": "user", "wait_note": "等客户"}))
        self.assertFalse(gs.waits_on_user({"waiting": True, "wait_who": "other", "wait_note": "等用户拍"}))

    def test_note_decides_when_old_session_cannot_say_who(self):
        """没换新的老会话写不了 who：按备注认。例子都是真实备注。"""
        for note in ("等用户拍方案、发客户话术", "已生效，等用户真机确认", "等你要不要摊开查", "这次修好后两台重装，再请用户试",
                     "待用户在真工单试用 0.4.1", "好的已用上；3 条拿不准等用户定", "已定逐项修逐项装，等挑下一项", "确认稿等用户批",
                     "待批准切5G复现Clash超时", "等授权读客户机告警留底"):
            with self.subTest(note=note):
                self.assertTrue(gs.waits_on_user({"waiting": True, "wait_note": note}))
        for note in ("", "等客户给 Y 模板样表", "等部署台合并部署", "用户已同意，#B 在做", "#B 在问用户能不能拖", "等客户定要不要去重",
                     "先停，等统一方案批了再做", "已上线，等 #3 下一批提交", "等微信审核模糊定位接口"):
            with self.subTest(note=note):
                self.assertFalse(gs.waits_on_user({"waiting": True, "wait_note": note}))

    def test_old_data_without_waiting_reads_fine(self):
        path = gs._path("k1")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"updated":"2026-01-01T00:00","main":"","goals":[{"title":"A","done_at":null,"doing":true},'
                        '{"title":"B","waiting":true,"wait_note":"等客户","wait_who":7}]}', encoding="utf-8")
        g, bad = gs.read("k1")["goals"]
        self.assertEqual((g["doing"], g["waiting"], g["wait_note"], g["wait_who"]), (True, False, "", ""))
        self.assertEqual(bad["wait_who"], "")

    def test_doing_on_finished_goal_is_refused(self):
        gs.add("k1", "A")
        gs.done("k1", 1)
        with self.assertRaises(ValueError):
            gs.doing("k1", 1)

    def test_bad_index_duplicate_limit_and_cut(self):
        gs.add("k1", "A")
        for fn, arg in ((gs.done, 0), (gs.done, 2), (gs.undo, 9), (gs.remove, -1)):
            with self.subTest(fn=fn.__name__, arg=arg), self.assertRaises(ValueError):
                fn("k1", arg)
        with self.assertRaises(ValueError):
            gs.add("k1", " A ")
        with self.assertRaises(ValueError):
            gs.add("k1", "  ")
        for i in range(11):
            gs.add("k1", f"g{i}")
        with self.assertRaises(ValueError):
            gs.add("k1", "overflow")
        self.assertEqual(len(gs.read("k1")["goals"]), 12)
        self.assertEqual(len(gs.add("k2", "长" * 100)["goals"][0]["title"]), 60)

    def test_main_cut_and_clear(self):
        self.assertEqual(len(gs.set_main("k1", "目" * 100)["main"]), 60)
        self.assertEqual(gs.set_main("k1", "")["main"], "")

    def test_atomic_write_leaves_no_temp(self):
        gs.add("k1", "A")
        self.assertEqual([p.name for p in gs.goals_dir().iterdir() if p.suffix != ".json" and p.name != ".goals.lock"], [])

    def test_unsafe_key_rejected(self):
        for key in ("../x", "a/b", "", None, "x" * 201):
            with self.subTest(key=key), self.assertRaises(ValueError):
                gs.read(key)


class AssigneeStoreTest(GoalStoreBase):
    SNAP = {"pane": "w1:p2", "name": "te-card-pi", "kind": "pi"}

    def test_add_defaults_and_normalizes_bad_assignee(self):
        self.assertIsNone(gs.add("k1", "A")["goals"][0]["assignee"])
        got = gs.add("k1", "B", self.SNAP)["goals"][1]
        self.assertEqual(got["assignee"], self.SNAP)
        for bad in ({"pane": "p", "name": "n", "kind": "shell"}, {"pane": "p", "name": "", "kind": "pi"},
                    {"pane": "", "name": "n", "kind": "pi"}, {"pane": "p", "name": "n"}, "w1:p2", ["x"], 7):
            with self.subTest(bad=bad):
                self.assertIsNone(gs.add("k2", f"T{len(gs.read('k2')['goals'])}", bad)["goals"][-1]["assignee"])

    def test_old_file_without_assignee_reads_none(self):
        path = gs._path("k1")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"updated":"2026-01-01T00:00","main":"","goals":[{"title":"A","done_at":null}]}', encoding="utf-8")
        self.assertIsNone(gs.read("k1")["goals"][0]["assignee"])

    def test_assignee_link_update_clear_keeps_state_and_title(self):
        gs.add("k1", "A")
        gs.doing("k1", 1)
        gs.waiting("k1", 1, "等客户")
        g = gs.assignee("k1", 1, self.SNAP)["goals"][0]
        self.assertEqual((g["title"], g["waiting"], g["wait_note"], g["doing"], g["assignee"]),
                         ("A", True, "等客户", False, self.SNAP))
        other = {"pane": "w1:p3", "name": "te-codex", "kind": "codex"}
        self.assertEqual(gs.assignee("k1", 1, other)["goals"][0]["assignee"], other)
        gs.done("k1", 1)
        g = gs.assignee("k1", 1, other)["goals"][0]
        self.assertTrue(g["done_at"])
        self.assertEqual(g["assignee"], other)
        g = gs.assignee("k1", 1, "")["goals"][0]
        self.assertIsNone(g["assignee"])
        self.assertTrue(g["done_at"])
        self.assertEqual(g["title"], "A")

    def test_assignee_out_of_range_does_not_write(self):
        gs.add("k1", "A")
        before = gs._path("k1").read_text(encoding="utf-8")
        for n in (0, 2, "1", True):
            with self.subTest(n=n), self.assertRaises(ValueError):
                gs.assignee("k1", n, self.SNAP)
        self.assertEqual(gs._path("k1").read_text(encoding="utf-8"), before)


class KeyResolveTest(GoalStoreBase):
    def line(self, **kw):
        return {"id": 7, "created": "2026-11-19T10:00", "state": "working", "pane": "w1:p1", "session": "sidA", **kw}

    def test_open_line_by_pane_or_session_wins_over_session_id(self):
        self.ledger(self.line())
        self.assertEqual(gs.key_for("w1:p1", "sidX")[0], "line-7-2026-11-19T10:00")
        self.assertEqual(gs.key_for(None, "sidA")[0], "line-7-2026-11-19T10:00")

    def test_no_line_or_closed_falls_back_to_session_id(self):
        self.ledger(self.line(state="closed"))
        self.assertEqual(gs.key_for("w1:p1", "sidA")[0], "sidA")
        self.tasks.unlink()
        self.assertEqual(gs.key_for("w1:p1", "sidA")[0], "sidA")

    def test_reused_id_with_other_created_does_not_share_goals(self):
        self.ledger(self.line())
        k1 = gs.key_for("w1:p1", None)[0]
        gs.add(k1, "旧线的目标")
        self.ledger(self.line(created="2026-11-20T09:30"))
        k2 = gs.key_for("w1:p1", None)[0]
        self.assertNotEqual(k1, k2)
        self.assertEqual(gs.read(k2)["goals"], [])

    def test_line_key_of_task_matches_key_for(self):
        t = self.line()
        self.ledger(t)
        self.assertEqual(gs.line_key(t), gs.key_for("w1:p1", None)[0])

    def test_no_pane_no_session_raises(self):
        self.ledger()
        with self.assertRaises(ValueError):
            gs.key_for(None, None)


class BadFileTest(GoalStoreBase):
    """坏文件：元素不是 dict / 缺 title / 类型不对，读、写都不抛（不然会拖垮会话页 feed）。"""

    def put(self, payload, key="k1"):
        d = gs.goals_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{key}.json").write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")

    def test_read_filters_bad_items_and_types(self):
        self.put({"updated": "2026-11-19T10:00", "main": 123, "goals": [
            "纯字符串", None, 7, {"title": 5}, {"done_at": "x"}, {"title": "  "},
            {"title": "好的", "done_at": 9, "doing": "yes"}, {"title": "也好", "done_at": "2026-11-19T10:00", "doing": True}]})
        got = gs.read("k1")
        self.assertEqual(got["main"], "")
        self.assertEqual(got["goals"], [{"title": "好的", "done_at": None, "doing": False, "waiting": False, "wait_note": "", "wait_who": "", "assignee": None},
                                        {"title": "也好", "done_at": "2026-11-19T10:00", "doing": True, "waiting": False, "wait_note": "", "wait_who": "", "assignee": None}])

    def test_write_on_top_of_bad_file_keeps_good_items(self):
        self.put({"updated": "x", "goals": [None, {"title": "A"}]})
        got = gs.add("k1", "B")
        self.assertEqual([g["title"] for g in got["goals"]], ["A", "B"])

    def test_truncated_or_non_dict_json_reads_as_empty(self):
        for text in ('{"goals": [', "[]", '"x"', '{"goals": "no"}'):
            with self.subTest(text=text):
                self.put(text)
                self.assertEqual(gs.read("k1")["goals"], [])


class LedgerReadFailureTest(GoalStoreBase):
    def test_broken_ledger_falls_back_to_session_id(self):
        self.tasks.write_text("{ 坏的", encoding="utf-8")
        self.assertEqual(gs.key_for("w1:p1", "sidA"), ("sidA", None))
        self.tasks.write_text(json.dumps({"tasks": "not-a-list"}), encoding="utf-8")
        self.assertEqual(gs.key_for("w1:p1", "sidA"), ("sidA", None))

    def test_concurrent_adds_do_not_lose_updates(self):
        import threading
        errors = []

        def go(i):
            try:
                gs.add("k1", f"g{i}")
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        ts = [threading.Thread(target=go, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertEqual(sorted(g["title"] for g in gs.read("k1")["goals"]), sorted(f"g{i}" for i in range(8)))


class FindLineCacheTest(GoalStoreBase):
    """find_line 在看板 feed 热路径上：台账没变就不重复读盘解析（按 inode+mtime+size 缓存），变了立刻看到。"""
    LINE = {"id": 7, "created": "2026-11-19T10:00", "state": "working", "pane": "w1:p1", "session": "sidA"}

    def count_parses(self, fn):
        with patch.object(gs.json, "loads", wraps=json.loads) as loads:
            fn()
        return loads.call_count

    def test_unchanged_ledger_parsed_once(self):
        self.ledger(self.LINE)
        self.assertEqual(gs.find_line("w1:p1")["id"], 7)
        self.assertEqual(self.count_parses(lambda: [gs.find_line("w1:p1"), gs.find_line("nope", "sidA"), gs.find_line("x")]), 0)

    def test_rewritten_ledger_is_seen_immediately(self):
        self.ledger(self.LINE)
        self.assertEqual(gs.find_line("w1:p1")["state"], "working")
        self.ledger(dict(self.LINE, state="closed"))
        self.assertIsNone(gs.find_line("w1:p1"))
        self.ledger(dict(self.LINE, state="working", pane="w9:p9"))   # 同样长度的改写也要认
        self.assertIsNone(gs.find_line("w1:p1"))
        self.assertEqual(gs.find_line("w9:p9")["id"], 7)

    def test_missing_then_restored_and_path_switch(self):
        self.ledger(self.LINE)
        self.assertIsNotNone(gs.find_line("w1:p1"))
        self.tasks.unlink()
        self.assertIsNone(gs.find_line("w1:p1"))
        self.ledger(self.LINE)
        self.assertIsNotNone(gs.find_line("w1:p1"))
        other = Path(self.tmp.name) / "other.json"
        other.write_text(json.dumps({"tasks": []}), encoding="utf-8")
        with patch.dict(os.environ, {"TOWER_TASKS_FILE": str(other)}):
            self.assertIsNone(gs.find_line("w1:p1"))
