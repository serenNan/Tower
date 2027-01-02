"""待拍事项交接及新 session 核实；所有 herdr/Bark 调用均 mock。"""
import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_resident_restart import (answer_tasks, registered, sample, restart,
                                         write_handoffs)
import tower_app.features.sessions.resident.resident_restart_runtime as runtime


def setUpModule():
    """这些用例的仓库路径是假的（/repo 等）：落点登记一律视为通过，不问本机 Git。"""
    global _REGISTERED
    _REGISTERED = registered()
    _REGISTERED.start()


def tearDownModule():
    _REGISTERED.stop()


class AwaitingHandoffTests(unittest.TestCase):
    def setUp(self):
        self.data = sample()
        self.pending = "1. 批准合并 abc123\n2. 选择日报时间"
        self.data["board"].update(state="待合", awaiting=self.pending)
        fresh = deepcopy(self.data["agent"])
        fresh["agent_session"] = {"value": "new-sid"}
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        write_handoffs(directory.name)
        self.system = Mock(root=Path(directory.name))
        answer_tasks(self.system)
        self.system.snapshot.return_value = self.data
        self.system.time.return_value = 1000
        self.system.monotonic.side_effect = [0, 1, 601]
        self.system.stamp.side_effect = [(1, 10), (2, 20)]
        self.system.valid_handoff.return_value = True
        self.system.verify_started.return_value = fresh
        self.system.verify_awaiting.return_value = True

    def test_both_prompts_carry_verbatim_pending_and_first_round_format(self):
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        old, new = [call.args[1] for call in self.system.prompt.call_args_list]
        for text in ("## 待拍事项", "原样逐条", self.pending):
            self.assertIn(text, old)
        for text in ("第一轮", "AWAITING:", self.pending):
            self.assertIn(text, new)
        self.system.verify_awaiting.assert_called_once_with(
            self.system.verify_started.return_value, self.pending.splitlines())

    def test_long_multiple_pending_items_are_complete_and_deduplicated(self):
        first = "同意合入部署台修复：" + "保留这段授权原话" * 20
        second = "选择日报发送时间：每天上午八点，合完后先试一台。"
        self.data["board"].update(awaiting=first[:80], awaiting_items=[first, second, first])
        later = deepcopy(self.data)
        later["board"]["awaiting_items"] = [second, "确认看板模型档位"]
        self.system.snapshot.side_effect = [self.data, later]
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        old, new = [call.args[1] for call in self.system.prompt.call_args_list]
        for prompt in (old, new):
            self.assertEqual(prompt.count(first), 1)
            self.assertEqual(prompt.count(second), 1)
        self.assertIn("确认看板模型档位", new)
        self.system.verify_awaiting.assert_called_once_with(
            self.system.verify_started.return_value, [first, second, "确认看板模型档位"])

    def test_empty_full_list_overrides_stale_short_summary(self):
        self.data["board"]["awaiting_items"] = []
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.verify_awaiting.assert_not_called()
        self.assertIn("重启前待拍事项：\n无", self.system.prompt.call_args.args[1])

    def test_original_pending_survives_board_clear_during_handoff(self):
        cleared = deepcopy(self.data)
        cleared["board"]["awaiting"] = "无"
        self.system.snapshot.side_effect = [self.data, cleared]
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.assertIn(self.pending, self.system.prompt.call_args.args[1])
        self.system.verify_awaiting.assert_called_once()

    def test_original_pending_survives_board_clear_before_handoff_prompt(self):
        cleared = deepcopy(self.data)
        cleared["board"]["awaiting"] = "无"
        self.system.snapshot.return_value = cleared
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        for call in self.system.prompt.call_args_list:
            self.assertIn(self.pending, call.args[1])
        self.system.verify_awaiting.assert_called_once()

    def test_takeover_prompt_failure_after_start_is_unverified_warning(self):
        self.system.prompt.side_effect = [None, ValueError("接管提示未送达")]
        with patch.object(restart, "RESIDENTS", restart.RESIDENTS[:1]), \
                contextlib.redirect_stdout(io.StringIO()):
            restart.run(self.system)
        self.system.start.assert_called_once()
        self.assertEqual(self.system.record.call_args.args[1], "重启成功但待拍未核实")
        self.system.bark.assert_called_once()

    def test_missing_new_pending_records_warning_and_barks_after_successful_restart(self):
        for error in (None, OSError("看板未落盘"), ValueError("新会话身份变化"),
                      TimeoutError("首轮未结束")):
            with self.subTest(error=error):
                self.setUp()
                self.system.verify_awaiting.return_value = False
                self.system.verify_awaiting.side_effect = error
                output = io.StringIO()
                with patch.object(restart, "RESIDENTS", restart.RESIDENTS[:1]), \
                        contextlib.redirect_stdout(output):
                    restart.run(self.system)
                self.system.start.assert_called_once()
                self.assertIn("重启成功但待拍未核实", output.getvalue())
                self.assertEqual(self.system.record.call_args.args[1], "重启成功但待拍未核实")
                self.system.bark.assert_called_once()

    def test_verified_pending_is_normal_success_without_bark(self):
        with patch.object(restart, "RESIDENTS", restart.RESIDENTS[:1]), \
                contextlib.redirect_stdout(io.StringIO()):
            restart.run(self.system)
        self.assertEqual(self.system.record.call_args.args[1], "已重启")
        self.system.bark.assert_not_called()

    def test_no_pending_does_not_wait_for_verification(self):
        for pending in ("", "无", " 无 "):
            with self.subTest(pending=pending):
                self.setUp()
                self.data["board"]["awaiting"] = pending
                restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
                self.system.verify_awaiting.assert_not_called()


class AwaitingRuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.system = runtime.System(Path(directory.name))
        self.agent = sample()["agent"]
        self.agent["agent_session"] = {"value": "new-sid"}
        self.system.agent = Mock(side_effect=lambda name: deepcopy(self.agent))
        self.directory = self.system.root / ".local/board-status"
        self.directory.mkdir(parents=True)
        self.path = self.directory / "new-sid.json"
        self.now = 0
        self.system.monotonic = lambda: self.now
        self.system.sleep = Mock(side_effect=self.advance)
        self.pending = ["待用户批准合并", "选择日报时间"]

    def advance(self, seconds):
        self.now += seconds

    def board(self, awaiting="待用户批准", sid="new-sid", **fields):
        self.path.write_text(json.dumps({"session_id": sid, "awaiting": awaiting, **fields}))

    def test_waits_for_new_session_board_and_finished_first_round(self):
        self.agent["agent_status"] = "working"
        self.board()
        def finish(seconds):
            self.advance(seconds)
            self.agent["agent_status"] = "done"
        self.system.sleep.side_effect = finish
        self.assertTrue(self.system.verify_awaiting(deepcopy(self.agent), self.pending))
        self.assertGreater(self.now, 0)

    def test_retries_missing_and_partial_board_until_first_round_writes_pending(self):
        writes = ["{", json.dumps({"session_id": "new-sid", "awaiting": "无"}),
                  json.dumps({"session_id": "new-sid", "awaiting": "待用户批准合并"})]
        def publish(seconds):
            self.advance(seconds)
            self.path.write_text(writes.pop(0))
        self.system.sleep.side_effect = publish
        self.assertTrue(self.system.verify_awaiting(self.agent, self.pending))
        self.assertEqual(self.system.sleep.call_count, 3)

    def test_bad_or_empty_new_board_never_uses_old_session_awaiting(self):
        (self.directory / "old-sid.json").write_text(json.dumps({
            "session_id": "old-sid", "awaiting": "旧会话等合并"}))
        for content in (None, "{", "[]", '{}',
                        '{"session_id":"old-sid","awaiting":"等合并"}',
                        '{"session_id":"new-sid","awaiting":null}',
                        '{"session_id":"new-sid","awaiting":"无"}',
                        '{"session_id":"new-sid","awaiting":"   "}'):
            with self.subTest(content=content):
                self.now = 0
                self.path.unlink(missing_ok=True)
                if content is not None:
                    self.path.write_text(content)
                self.assertFalse(self.system.verify_awaiting(self.agent, self.pending))
                self.assertGreaterEqual(self.now, 300)
                self.assertLessEqual(self.now, 302)

    def test_pending_while_still_working_does_not_count_as_finished(self):
        self.agent["agent_status"] = "working"
        self.board()
        self.assertFalse(self.system.verify_awaiting(self.agent, self.pending))
        self.assertGreaterEqual(self.now, 300)

    def test_unrelated_nonempty_awaiting_is_not_verified(self):
        self.board("选择晚饭吃什么")
        self.assertFalse(self.system.verify_awaiting(self.agent, self.pending))
        self.assertGreaterEqual(self.now, 300)

    def test_one_overlapping_item_is_enough_and_full_list_is_used(self):
        self.board("这是摘要" * 30, awaiting_items=["其他新问题", "选择日报时间：上午八点？"])
        self.assertTrue(self.system.verify_awaiting(self.agent, self.pending))

    def test_matching_item_written_after_120_seconds_is_accepted(self):
        self.board("无")
        def publish(seconds):
            self.advance(seconds)
            if self.now >= 180:
                self.board("待用户批准合并")
        self.system.sleep.side_effect = publish
        self.assertTrue(self.system.verify_awaiting(self.agent, self.pending))
        self.assertGreaterEqual(self.now, 180)

    def test_session_change_during_verification_fails_closed(self):
        expected = deepcopy(self.agent)
        self.agent["agent_session"] = {"value": "third-sid"}
        self.board()
        with self.assertRaisesRegex(ValueError, "身份变化"):
            self.system.verify_awaiting(expected, self.pending)


if __name__ == "__main__":
    unittest.main()
