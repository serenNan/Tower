"""tg_topic_common.py::_send 的重试单测：mock urllib.request.urlopen 和
time.sleep，不真调网络、不真等待。"""
import importlib.util
import json
import os
import socket
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_topic_common.py"

_spec = importlib.util.spec_from_file_location("tower_plugins.telegram.tg_topic_common", SCRIPT)
common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(common)


class FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


class TestSendRetry(unittest.TestCase):
    def test_success_first_try_no_retry_no_sleep(self):
        with mock.patch.object(common.urllib.request, "urlopen", return_value=FakeResp()) as op, \
             mock.patch.object(common.time, "sleep") as sl:
            common._send("tok", "-1", 18, "hi")
        self.assertEqual(op.call_count, 1)
        sl.assert_not_called()

    def test_first_fails_retryable_second_succeeds_one_call_recorded(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError("boom")
            return FakeResp()

        with mock.patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(common.time, "sleep") as sl:
            common._send("tok", "-1", 18, "hi")
        self.assertEqual(calls["n"], 2)
        sl.assert_called_once_with(common.RETRY_DELAYS[0])

    def test_no_deadline_retries_full_backoff_sequence_then_raises(self):
        """无 deadline（如单测直调）：按 RETRY_DELAYS 退避到底，全部失败才抛出。"""
        with mock.patch.object(common.urllib.request, "urlopen",
                                side_effect=socket.timeout("timed out")) as op, \
             mock.patch.object(common.time, "sleep") as sl:
            with self.assertRaises(Exception):
                common._send("tok", "-1", 18, "hi")
        self.assertEqual(op.call_count, len(common.RETRY_DELAYS) + 1)
        self.assertEqual([c.args[0] for c in sl.call_args_list], list(common.RETRY_DELAYS))

    def test_deadline_stops_retry_before_exceeding_budget(self):
        """deadline 给了：下一次尝试+它之后的等待放不下就提前放弃，不逼近 deadline。"""
        # 起点 t=0；第一次尝试失败后，剩余预算只够一次 SEND_TIMEOUT，放不下 RETRY_DELAYS[0]
        # 的等待+下一次尝试，应该直接放弃，不再 sleep。
        clock = {"t": 0.0}

        def fake_monotonic():
            return clock["t"]

        def fake_urlopen(req, timeout=None):
            raise socket.timeout("timed out")

        deadline = common.SEND_TIMEOUT + 0.5  # 只够第一次尝试，放不下第一次重试
        with mock.patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen) as op, \
             mock.patch.object(common.time, "sleep") as sl, \
             mock.patch.object(common.time, "monotonic", side_effect=fake_monotonic):
            with self.assertRaises(Exception):
                common._send("tok", "-1", 18, "hi", deadline=deadline)
        self.assertEqual(op.call_count, 1)
        sl.assert_not_called()

    def test_429_retried(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError("url", 429, "too many", {}, None)
            return FakeResp()

        with mock.patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(common.time, "sleep"):
            common._send("tok", "-1", 18, "hi")
        self.assertEqual(calls["n"], 2)

    def test_5xx_retries_then_succeeds(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError("url", 502, "bad gateway", {}, None)
            return FakeResp()

        with mock.patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(common.time, "sleep"):
            common._send("tok", "-1", 18, "hi")
        self.assertEqual(calls["n"], 2)

    def test_timeout_retries_then_still_fails_raises(self):
        with mock.patch.object(common.urllib.request, "urlopen",
                                side_effect=socket.timeout("timed out")) as op, \
             mock.patch.object(common.time, "sleep") as sl:
            with self.assertRaises(Exception):
                common._send("tok", "-1", 18, "hi")
        self.assertEqual(op.call_count, len(common.RETRY_DELAYS) + 1)
        self.assertEqual([c.args[0] for c in sl.call_args_list], list(common.RETRY_DELAYS))

    def test_4xx_not_retried(self):
        with mock.patch.object(common.urllib.request, "urlopen",
                                side_effect=urllib.error.HTTPError("url", 400, "bad", {}, None)) as op, \
             mock.patch.object(common.time, "sleep") as sl:
            with self.assertRaises(urllib.error.HTTPError):
                common._send("tok", "-1", 18, "hi")
        self.assertEqual(op.call_count, 1)
        sl.assert_not_called()

    def test_first_attempt_plus_first_retry_fits_stop_hook_budget(self):
        """至少一次重试要能在 8s 预算内跑完：第一次尝试 + 第一档退避 + 第二次尝试
        <= TIMEOUT_TOTAL。更晚的退避档（5s/10s）本就是超预算时靠 deadline 提前放弃的，
        不强求全部挤下（见 test_deadline_stops_retry_before_exceeding_budget）。"""
        self.assertLessEqual(common.SEND_TIMEOUT * 2 + common.RETRY_DELAYS[0], common.TIMEOUT_TOTAL)


class TestSendReplyParameters(unittest.TestCase):
    def test_reply_to_adds_reply_parameters_with_allow_sending_without_reply(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["data"] = req.data
            return FakeResp()

        with mock.patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen):
            common._send("tok", "-1", 18, "hi", reply_to=456)
        parsed = dict(x.split("=", 1) for x in captured["data"].decode().split("&"))
        rp = json.loads(urllib_unquote(parsed["reply_parameters"]))
        self.assertEqual(rp, {"message_id": 456, "allow_sending_without_reply": True})

    def test_no_reply_to_omits_reply_parameters(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["data"] = req.data
            return FakeResp()

        with mock.patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen):
            common._send("tok", "-1", 18, "hi")
        self.assertNotIn(b"reply_parameters", captured["data"])


def urllib_unquote(s):
    import urllib.parse
    return urllib.parse.unquote_plus(s)


class TestSendFailureLogging(unittest.TestCase):
    """push_text 里 _send 最终失败仍走既有 _log，只记一行——覆盖调用方视角。"""

    def test_push_text_logs_once_when_send_exhausts_retries(self):
        import json
        import subprocess as sp
        import tempfile
        import time as time_mod
        import urllib.request as urllib_request_mod

        push_script = REPO / "skills/central-hub/scripts/tg_topic_push.py"
        spec = importlib.util.spec_from_file_location("tg_topic_push_for_common_test", push_script)
        push = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(push)

        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "tg-topic-push.log"

            def fake_run(cmd, **kw):
                if str(push.TASKS_PY) in cmd and "list" in cmd:
                    task = {"id": 1, "title": "t", "pane": "w1:pA", "session": "s1",
                             "state": "running", "topic": 18, "report": ""}
                    return sp.CompletedProcess(cmd, 0, json.dumps([task]), "")
                return sp.CompletedProcess(cmd, 0, "", "")

            # urllib.request 与 time 是标准库单例模块，不论 tg_topic_common 被 import 几次
            # 都指向同一个模块对象，patch 全局即可影响 push_text 实际走到的 _send。
            with mock.patch.dict(push.os.environ, {"TOWER_TG_PUSH_LOG": str(log_path),
                                                     "TELEGRAM_BOT_TOKEN": "tok"}), \
                 mock.patch.object(push.subprocess, "run", side_effect=fake_run), \
                 mock.patch.object(urllib_request_mod, "urlopen",
                                    side_effect=urllib.error.URLError("boom")), \
                 mock.patch.object(time_mod, "sleep"):
                push.push_text("w1:pA", "正文", session="s1")

            lines = log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("task=1", lines[0])


class TestCtxLine(unittest.TestCase):
    """_ctx_line 只管拼 ctx.py 调用参数 + 取输出末行，取值逻辑本身在 ctx.py 里测。"""

    def test_no_transcript_returns_empty_without_calling_ctx(self):
        with mock.patch.object(common.subprocess, "run") as run:
            self.assertEqual(common._ctx_line(None), "")
        run.assert_not_called()

    def test_passes_status_and_cwd_flags(self):
        captured = {}

        def fake_run(cmd, **kw):
            captured["cmd"] = cmd
            return common.subprocess.CompletedProcess(cmd, 0, "Opus 5 · medium · Tower\n", "")

        with mock.patch.object(common.subprocess, "run", side_effect=fake_run):
            got = common._ctx_line("/fake.jsonl", cwd="/Users/x/Projects/Tower")
        self.assertEqual(got, "Opus 5 · medium · Tower")
        cmd = captured["cmd"]
        self.assertIn("--status", cmd)
        self.assertEqual(cmd[cmd.index("--cwd") + 1], "/Users/x/Projects/Tower")
        self.assertEqual(cmd[cmd.index("--file") + 1], "/fake.jsonl")

    def test_missing_cwd_falls_back_to_getcwd(self):
        captured = {}

        def fake_run(cmd, **kw):
            captured["cmd"] = cmd
            return common.subprocess.CompletedProcess(cmd, 0, "Tower\n", "")

        with mock.patch.object(common.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(common.os, "getcwd", return_value="/here"):
            common._ctx_line("/fake.jsonl")
        cmd = captured["cmd"]
        self.assertEqual(cmd[cmd.index("--cwd") + 1], "/here")

    def test_non_zero_returncode_returns_empty(self):
        with mock.patch.object(common.subprocess, "run",
                                return_value=common.subprocess.CompletedProcess([], 1, "", "")):
            self.assertEqual(common._ctx_line("/fake.jsonl"), "")

    def test_exception_returns_empty(self):
        with mock.patch.object(common.subprocess, "run", side_effect=OSError("boom")):
            self.assertEqual(common._ctx_line("/fake.jsonl"), "")


class TestInbox(unittest.TestCase):
    """route 写、push 消费的 pane 级 inbox 状态文件：TOWER_TG_INBOX_DIR 隔离到临时目录。"""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = os.environ.get("TOWER_TG_INBOX_DIR")
        os.environ["TOWER_TG_INBOX_DIR"] = self.td.name
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._old is None:
            os.environ.pop("TOWER_TG_INBOX_DIR", None)
        else:
            os.environ["TOWER_TG_INBOX_DIR"] = self._old

    def test_append_then_consume_returns_id_and_clears_file(self):
        common.inbox_append("w1:pA", 111, ts=100.0)
        got = common.inbox_consume("w1:pA", max_ts=200.0)
        self.assertEqual(got, 111)
        self.assertEqual(common.inbox_consume("w1:pA", max_ts=200.0), None)

    def test_consume_picks_last_due_entry_among_several(self):
        common.inbox_append("w1:pA", 1, ts=100.0)
        common.inbox_append("w1:pA", 2, ts=101.0)
        got = common.inbox_consume("w1:pA", max_ts=200.0)
        self.assertEqual(got, 2)

    def test_later_entries_kept_for_next_turn(self):
        common.inbox_append("w1:pA", 1, ts=100.0)
        common.inbox_append("w1:pA", 2, ts=999.0)  # 下一轮才到
        got = common.inbox_consume("w1:pA", max_ts=200.0)
        self.assertEqual(got, 1)
        # 更晚的那条还在，第二轮能拿到
        got2 = common.inbox_consume("w1:pA", max_ts=1000.0)
        self.assertEqual(got2, 2)

    def test_no_due_entry_returns_none_and_keeps_file(self):
        common.inbox_append("w1:pA", 1, ts=500.0)
        got = common.inbox_consume("w1:pA", max_ts=10.0)
        self.assertIsNone(got)
        self.assertEqual(common.inbox_consume("w1:pA", max_ts=1000.0), 1)

    def test_missing_file_consume_returns_none_no_error(self):
        self.assertIsNone(common.inbox_consume("w1:pNoSuch", max_ts=100.0))

    def test_corrupt_line_skipped_not_fatal(self):
        path = common._inbox_path("w1:pA")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json\n" + json.dumps({"message_id": 5, "ts": 1.0}) + "\n",
                         encoding="utf-8")
        got = common.inbox_consume("w1:pA", max_ts=10.0)
        self.assertEqual(got, 5)

    def test_concurrent_panes_do_not_cross_talk(self):
        common.inbox_append("w1:pA", 1, ts=1.0)
        common.inbox_append("w1:pB", 2, ts=1.0)
        self.assertEqual(common.inbox_consume("w1:pA", max_ts=10.0), 1)
        self.assertEqual(common.inbox_consume("w1:pB", max_ts=10.0), 2)


if __name__ == "__main__":
    unittest.main()


class TestBuildMessageHeader(unittest.TestCase):
    """话题就是该会话的单间，不带 #id 标题；会话自己写了也去掉。"""
    TASK = {"id": 4, "title": "TG 手机不推送跟进"}

    def test_no_header_and_model_written_header_dropped(self):
        for first in ("#4 TG 手机不推送跟进", "*#4 TG 手机不推送跟进*", "#4 别的标题"):
            msg = common._build_message(self.TASK, f"{first}\n问题找到了", "🤖 x")
            self.assertEqual(msg, "问题找到了\n🤖 x", first)

    def test_other_id_or_plain_body_kept(self):
        msg = common._build_message(self.TASK, "#40 另一件\n正文", "")
        self.assertEqual(msg, "#40 另一件\n正文")
