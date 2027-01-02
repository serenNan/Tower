"""后台写手一次运行：self 不写、锁防重入、游标增量、纯问答只更新现状、失败静默保留上一版、不落进度文件之外的东西。"""
import fcntl
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import draft_run as dr, todo_mcp

SID = "sid-1"


def line(role, content, ts):
    return json.dumps(dict(type=role, uuid=f"{role}{ts}", timestamp=ts, message=dict(role=role, content=content)))


def work_turn(n):
    return [line("user", f"需求{n}", f"2026-11-19T10:0{n}:00Z"),
            line("assistant", [dict(type="tool_use", id="x", name="Edit", input={"file_path": "/a/b.py"}),
                               dict(type="text", text="改好了，测试通过。")], f"2026-11-19T10:0{n}:30Z")]


def reply(todos, status="现状X", nxt="下一步Y"):
    return json.dumps({"todos": todos, "status": status, "next": nxt}, ensure_ascii=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        env = {"TOWER_TODOS_DIR": str(self.tmp / "todos"), "TOWER_LOCAL_ENV": str(self.tmp / "tower.env"),
               "TOWER_TODO_WRITER": "ds"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("TOWER_TODO_DS_SESSIONS", None)
        self.tp = self.tmp / "t.jsonl"
        self.calls = []

    def transcript(self, *turns):
        self.tp.write_text("\n".join(l for t in turns for l in t) + "\n", encoding="utf-8")

    def caller(self, text):
        def call(msgs):
            self.calls.append(msgs)
            return text, {"prompt_tokens": 10, "completion_tokens": 5}, 0.1
        return call

    def saved(self):
        return json.loads((self.tmp / "todos" / f"{SID}.json").read_text(encoding="utf-8"))


class TestDraftRun(Base):
    def test_self_mode_does_nothing(self):
        self.transcript(work_turn(1))
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "self"}):
            self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([]))), "skip-self")
        self.assertEqual(self.calls, [])
        self.assertFalse((self.tmp / "todos").exists())

    def test_writes_panel_with_extra_fields(self):
        self.transcript(work_turn(1))
        out = dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "in_progress"}])))
        self.assertEqual(out, "ok")
        d = self.saved()
        self.assertEqual((d["status"], d["next"], d["writer"]), ("现状X", "下一步Y", "ds"))
        self.assertEqual(d["todos"][0]["content"], "做 A")
        self.assertTrue(d["cursor"])
        self.assertEqual(todo_mcp.load(SID)["todos"][0]["status"], "in_progress")

    def test_cursor_makes_second_run_a_noop_until_new_turn(self):
        self.transcript(work_turn(1))
        dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "pending"}])))
        self.calls.clear()
        self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([]))), "unchanged")
        self.assertEqual(len(self.calls), 0)
        self.transcript(work_turn(1), work_turn(2))
        self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "pending"}]))), "ok")
        self.assertEqual(len(self.calls), 1)

    def test_lock_held_means_skip_without_calling_model(self):
        self.transcript(work_turn(1))
        (self.tmp / "todos").mkdir()
        with open(self.tmp / "todos" / f"{SID}.lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([]))), "busy")
        self.assertEqual(self.calls, [])

    def test_quiet_turn_updates_status_but_not_list(self):
        self.transcript(work_turn(1))
        dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "in_progress"}])))
        quiet = [line("user", "你好吗", "2026-11-19T10:09:00Z"), line("assistant", [dict(type="text", text="好的。")], "2026-11-19T10:09:05Z")]
        self.transcript(work_turn(1), quiet)
        dr.run(SID, str(self.tp), self.caller(reply([], "闲聊中", "无")))
        d = self.saved()
        self.assertEqual([t["content"] for t in d["todos"]], ["做 A"])
        self.assertEqual((d["status"], d["next"]), ("闲聊中", "无"))

    def test_failure_keeps_previous_logs_one_line_and_does_not_advance_cursor(self):
        self.transcript(work_turn(1))
        dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "pending"}])))
        before = self.saved()
        self.transcript(work_turn(1), work_turn(2))

        def boom(msgs):
            raise OSError("connection refused")
        self.assertEqual(dr.run(SID, str(self.tp), boom), "fail")
        self.assertEqual(self.saved(), before)
        log = (self.tmp / "todos" / "ds-writer.log").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(log), 1)
        self.assertIn("connection refused", log[0])
        self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "completed"}]))), "ok")  # 下轮照常重试

    def test_garbage_reply_is_failure_not_overwrite(self):
        self.transcript(work_turn(1))
        self.assertEqual(dr.run(SID, str(self.tp), self.caller("抱歉我不会")), "fail")
        self.assertFalse((self.tmp / "todos" / f"{SID}.json").exists())

    def test_no_turns_and_missing_transcript_are_quiet(self):
        self.tp.write_text("not json\n", encoding="utf-8")
        self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([]))), "no-turns")
        self.assertEqual(dr.run(SID, str(self.tmp / "nope.jsonl"), self.caller(reply([]))), "no-turns")

    def test_main_never_raises(self):
        self.assertEqual(dr.main([]), 0)
        self.assertEqual(dr.main([SID, str(self.tmp / "nope.jsonl")]), 0)


class TestDirtyRerun(Base):
    """拿不到锁不是丢弃：写 dirty 标记，持锁方跑完看到标记再跑一次，会话最后一轮不会停在旧面板。"""

    def test_busy_leaves_dirty_marker_with_transcript_path(self):
        self.transcript(work_turn(1))
        (self.tmp / "todos").mkdir()
        with open(self.tmp / "todos" / f"{SID}.lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(dr.run(SID, str(self.tp), self.caller(reply([]))), "busy")
        self.assertEqual((self.tmp / "todos" / f"{SID}.dirty").read_text(encoding="utf-8"), str(self.tp))

    def test_holder_reruns_once_when_second_stop_arrived_meanwhile(self):
        self.transcript(work_turn(1))
        seen = {}

        def call(msgs):
            self.calls.append(msgs)
            if len(self.calls) == 1:  # 第一次调模型期间，后台通知又触发了一个 Stop：它拿不到锁
                self.transcript(work_turn(1), work_turn(2))
                seen["inner"] = dr.run(SID, str(self.tp), self.caller(reply([])))
                return reply([{"content": "做 A", "status": "in_progress"}], "现状一"), {}, 0.1
            return reply([{"content": "做 A", "status": "in_progress"}], "现状二"), {}, 0.1
        dr.run(SID, str(self.tp), call)
        self.assertEqual(seen["inner"], "busy")
        self.assertEqual(len(self.calls), 2)
        d = self.saved()
        self.assertEqual(d["status"], "现状二")  # 面板跟上了最后一轮
        self.assertFalse((self.tmp / "todos" / f"{SID}.dirty").exists())

    def test_no_marker_means_single_run(self):
        self.transcript(work_turn(1))
        dr.run(SID, str(self.tp), self.caller(reply([{"content": "做 A", "status": "pending"}])))
        self.assertEqual(len(self.calls), 1)

    def test_rerun_is_capped(self):
        self.transcript(work_turn(1))
        dirty = self.tmp / "todos" / f"{SID}.dirty"

        def call(msgs):
            self.calls.append(msgs)
            self.transcript(*[work_turn(i) for i in range(1, len(self.calls) + 2)])
            dirty.write_text(str(self.tp), encoding="utf-8")  # 每次都有新的 Stop 在排队
            return reply([{"content": "做 A", "status": "pending"}]), {}, 0.1
        dr.run(SID, str(self.tp), call)
        self.assertLessEqual(len(self.calls), 1 + dr.MAX_RERUN)


class TestCursorAndLog(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(dr, "RECHECK_SEC", 0)
        p.start()
        self.addCleanup(p.stop)

    def test_reply_landing_late_is_picked_up_by_recheck(self):
        """Stop 时末条助手回复还没落盘：写完后再读一次，回复补落了就补写一次。"""
        early = [line("user", "需求1", "2026-11-19T10:01:00Z"),
                 line("assistant", [dict(type="tool_use", id="x", name="Edit", input={"file_path": "/a/b.py"})], "2026-11-19T10:01:10Z")]
        late = [line("assistant", [dict(type="text", text="改好了，测试通过，等你拍要不要合。" * 3)], "2026-11-19T10:01:30Z")]
        self.transcript(early)

        def call(msgs):
            self.calls.append(msgs)
            if len(self.calls) == 1:
                self.transcript(early, late)  # 第一次调模型期间回复落盘
            return reply([{"content": "做 A", "status": "in_progress"}], f"现状{len(self.calls)}"), {}, 0.1
        dr.run(SID, str(self.tp), call)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.saved()["status"], "现状2")
        self.assertIn("改好了", self.calls[1][1]["content"])

    def test_cursor_changes_when_last_turn_gets_its_reply(self):
        early = [line("user", "需求1", "2026-11-19T10:01:00Z")]
        late = [line("assistant", [dict(type="text", text="好了。")], "2026-11-19T10:01:30Z")]
        self.transcript(early)
        dr.run(SID, str(self.tp), self.caller(reply([], "刚开始")))
        c1 = self.saved()["cursor"]
        self.transcript(early, late)
        dr.run(SID, str(self.tp), self.caller(reply([], "做完了")))
        self.assertNotEqual(self.saved()["cursor"], c1)

    def test_log_is_truncated_to_cap_keeping_newest(self):
        d = self.tmp / "todos"
        d.mkdir()
        (d / dr.LOG).write_text("旧行\n" * 100000, encoding="utf-8")
        dr.log(SID, "最新一行")
        text = (d / dr.LOG).read_text(encoding="utf-8")
        self.assertLessEqual(len(text.encode("utf-8")), dr.LOG_MAX)
        self.assertTrue(text.rstrip().endswith("最新一行"))


if __name__ == "__main__":
    unittest.main()
