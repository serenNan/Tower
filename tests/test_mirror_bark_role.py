"""Bark 角色判定：有活跃正式台账身份（task 存在、state 非 closed、session 等于该 sid）的会话，
即使 tower-messages 里登记了父会话，也算正式任务线，整任务完成照常推；只有查不到正式台账记录的
才继续按「子 agent 由父会话报」抑制。台账只读、不 import tower_app，全 mock 不联网。"""
import json, os
from unittest import mock

from tests import test_mirror_bark_event as B

PID = B.PID
SID = B.SID
PARENT = "sid-parent"


class Ledger(B.Base):
    def setUp(self):
        super().setUp()
        self.ledger = self.tmp / "tasks.json"
        env = mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(self.ledger)})
        env.start()
        self.addCleanup(env.stop)
        self.write_ledger([])

    def write_ledger(self, tasks):
        """真实台账顶层是 {"tasks": [...]}；也支持裸 list。"""
        self.ledger.write_text(json.dumps({"next_id": 1, "tasks": tasks}, ensure_ascii=False), encoding="utf-8")

    def task(self, **kw):
        base = {"id": "T1", "session": SID, "pane": PID, "state": "running", "hub": "personal"}
        base.update(kw)
        return base

    def done(self, now=1010, text="做完了\nREPORT #H 测试线"):
        self.state("完成", state_at="2026-10-17T10:00:05")
        self.say(now, text)


class Role(Ledger):
    def test_formal_task_with_parent_still_notifies(self):
        """正式任务线（有活跃台账身份）挂了父会话，也算正式身份：完成照常推。"""
        self.tick(1000)
        self.parent_of(SID, PARENT)
        self.write_ledger([self.task()])
        self.done()
        self.assertEqual(self.n.call_count, 1)

    def test_helper_with_parent_but_no_record_still_suppressed(self):
        self.tick(1000)
        self.parent_of(SID, PARENT)
        self.done()
        self.n.assert_not_called()

    def test_closed_record_does_not_exempt(self):
        """号复用后旧记录是 closed，不能给新助手豁免。"""
        self.tick(1000)
        self.parent_of(SID, PARENT)
        self.write_ledger([self.task(state="closed")])
        self.done()
        self.n.assert_not_called()

    def test_record_of_other_sid_on_same_pane_does_not_exempt(self):
        """同 pane 换了 sid（pane 复用）：别的 sid 的旧记录不借用。"""
        self.tick(1000)
        self.parent_of(SID, PARENT)
        self.write_ledger([self.task(session="sid-old", state="running")])
        self.done()
        self.n.assert_not_called()

    def test_no_parent_keeps_notifying_without_any_record(self):
        self.tick(1000)
        self.done()
        self.assertEqual(self.n.call_count, 1)

    def test_ledger_path_read_at_call_time(self):
        """台账路径调用时读环境变量，不在 import 时定死。"""
        self.tick(1000)
        self.parent_of(SID, PARENT)
        another = self.tmp / "another-tasks.json"
        another.write_text(json.dumps([self.task()], ensure_ascii=False), encoding="utf-8")
        os.environ["TOWER_TASKS_FILE"] = str(another)
        self.done()
        self.assertEqual(self.n.call_count, 1)

    def test_unreadable_ledger_keeps_formal_completion(self):
        """台账读坏了不能永久吞正式任务完成：仍按完成推。"""
        self.tick(1000)
        self.parent_of(SID, PARENT)
        self.ledger.write_text("{坏掉的 json", encoding="utf-8")
        self.done()
        self.assertEqual(self.n.call_count, 1)
