"""progress_report.py 的单测：Stop hook，把这一轮进度写进业务项目的
.local/progress.json。不碰真实 Tower 主仓库台账（mock 掉 subprocess），
不碰真实项目目录（临时目录当 cwd）。"""
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/progress_report.py"

_spec = importlib.util.spec_from_file_location("progress_report", SCRIPT)
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)


def _write_transcript(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    for d in lines:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")
    f.close()
    return f.name


def _assistant(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


class TestLastActionExtraction(unittest.TestCase):
    def test_first_line_flattened_and_truncated(self):
        path = _write_transcript([
            {"type": "user", "message": {"content": "hi"}},
            _assistant("第一行  带  多余空格\n第二行不算"),
        ])
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        text = pr._last_assistant_text(path)
        self.assertEqual(pr._last_action(text), "第一行 带 多余空格")

    def test_truncates_to_60_chars(self):
        long_line = "a" * 100
        path = _write_transcript([_assistant(long_line)])
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        text = pr._last_assistant_text(path)
        action = pr._last_action(text)
        self.assertEqual(len(action), 60)
        self.assertEqual(action, "a" * 60)

    def test_uses_last_assistant_message_not_earlier_ones(self):
        path = _write_transcript([
            _assistant("早先那轮"),
            {"type": "user", "message": {"content": "继续"}},
            _assistant("最新这轮"),
        ])
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        text = pr._last_assistant_text(path)
        self.assertEqual(pr._last_action(text), "最新这轮")

    def test_ignores_tool_use_blocks(self):
        content_msg = {
            "type": "assistant",
            "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {}},
                {"type": "text", "text": "读完了"},
            ]},
        }
        path = _write_transcript([content_msg])
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        text = pr._last_assistant_text(path)
        self.assertEqual(pr._last_action(text), "读完了")

    def test_no_assistant_message_returns_none(self):
        """transcript 里压根没有 assistant 消息（比如还没 flush 完整）要能
        跟"有 assistant 消息但只有 tool_use、没文字"区分开——前者返回 None
        让调用方跳过写入，不能覆盖已有记录。"""
        path = _write_transcript([{"type": "user", "message": {"content": "hi"}}])
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        self.assertIsNone(pr._last_assistant_text(path))

    def test_assistant_message_with_only_tool_use_returns_empty_string(self):
        content_msg = {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]},
        }
        path = _write_transcript([content_msg])
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        self.assertEqual(pr._last_assistant_text(path), "")


class TestAwaitingExtraction(unittest.TestCase):
    def test_extracts_content_after_awaiting(self):
        text = "干了点活\nAWAITING: 等用户确认方案\n收尾"
        self.assertEqual(pr._awaiting(text), "等用户确认方案")

    def test_awaiting_wu_means_empty(self):
        text = "干完了\nAWAITING: 无"
        self.assertEqual(pr._awaiting(text), "")

    def test_no_awaiting_line_means_empty(self):
        text = "干完了，没有等待事项"
        self.assertEqual(pr._awaiting(text), "")

    def test_awaiting_not_required_to_be_last_line(self):
        text = "AWAITING: 等 review\n后面还有别的话"
        self.assertEqual(pr._awaiting(text), "等 review")


class TestResolveState(unittest.TestCase):
    def test_ledger_task_wins_state_as_is(self):
        task = {"id": 4, "title": "会话进度上报", "state": "open"}
        state, source = pr._resolve_state(task, "随便什么文本 BLOCKED")
        self.assertEqual(state, "open")
        self.assertEqual(source, "ledger")

    def test_no_task_awaiting_wins(self):
        state, source = pr._resolve_state(None, "AWAITING: 等确认")
        self.assertEqual(state, "awaiting")
        self.assertEqual(source, "inferred")

    def test_no_task_blocked_keyword(self):
        state, source = pr._resolve_state(None, "卡住了 BLOCKED 在等外部依赖")
        self.assertEqual(state, "blocked")
        self.assertEqual(source, "inferred")

    def test_no_task_default_running(self):
        state, source = pr._resolve_state(None, "正常干活中")
        self.assertEqual(state, "running")
        self.assertEqual(source, "inferred")


class TestFindTask(unittest.TestCase):
    TASKS_JSON = json.dumps([
        {"id": 1, "title": "别的任务", "state": "closed", "session": ""},
        {"id": 4, "title": "会话进度上报", "state": "running", "session": "sess-abc"},
    ])

    def test_matches_by_session(self):
        fake = mock.Mock(stdout=self.TASKS_JSON)
        with mock.patch.object(pr.subprocess, "run", return_value=fake) as m:
            task = pr._find_task("sess-abc")
        self.assertEqual(task["id"], 4)
        self.assertEqual(task["title"], "会话进度上报")
        # cwd 应该指向 Tower 主仓库根（可被 TOWER_REPO 覆盖），不是 worktree
        self.assertEqual(m.call_args.kwargs["cwd"], pr._tower_repo())

    def test_no_match_returns_none(self):
        fake = mock.Mock(stdout=self.TASKS_JSON)
        with mock.patch.object(pr.subprocess, "run", return_value=fake):
            task = pr._find_task("no-such-session")
        self.assertIsNone(task)

    def test_empty_session_id_returns_none_without_calling_subprocess(self):
        with mock.patch.object(pr.subprocess, "run") as m:
            task = pr._find_task("")
        self.assertIsNone(task)
        m.assert_not_called()

    def test_tower_repo_env_override(self):
        with mock.patch.dict(pr.os.environ, {"TOWER_REPO": "/tmp/fake-tower"}):
            self.assertEqual(pr._tower_repo(), "/tmp/fake-tower")


class TestWriteEntryLocking(unittest.TestCase):
    def test_creates_lock_file_and_writes_entry(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / ".local" / "progress.json")
            pr._write_entry(path, "s1", {"session_id": "s1", "state": "running"})
            self.assertTrue(Path(path + ".lock").exists())
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(data["sessions"]["s1"]["state"], "running")

    def test_second_write_overwrites_same_session_preserves_others(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / ".local" / "progress.json")
            pr._write_entry(path, "s1", {"session_id": "s1", "state": "running"})
            pr._write_entry(path, "s2", {"session_id": "s2", "state": "awaiting"})
            pr._write_entry(path, "s1", {"session_id": "s1", "state": "blocked"})
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(data["sessions"]["s1"]["state"], "blocked")
            self.assertEqual(data["sessions"]["s2"]["state"], "awaiting")
            self.assertEqual(len(data["sessions"]), 2)


class TestLastAssistantMessageField(unittest.TestCase):
    """hook payload 自带 last_assistant_message 字段——实测发现 Stop 触发
    那一刻 transcript 文件可能还没 flush 完最后一条 assistant 记录，这个
    字段是同步权威数据，必须优先用它，不能只信 transcript 解析。"""

    def test_payload_field_wins_over_transcript_parse(self):
        # transcript 里压根没有 assistant 消息（模拟触发那一刻还没 flush 完），
        # 但 payload 自带 last_assistant_message——必须用这个字段的内容。
        transcript = _write_transcript([{"type": "user", "message": {"content": "hi"}}])
        self.addCleanup(lambda: Path(transcript).unlink(missing_ok=True))
        with tempfile.TemporaryDirectory() as cwd:
            payload = {
                "session_id": "sess-field",
                "transcript_path": transcript,
                "cwd": cwd,
                "last_assistant_message": "来自 payload 字段\nAWAITING: 无",
                "hook_event_name": "Stop",
            }
            with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps(payload))), \
                 mock.patch.object(pr, "_find_task", return_value=None):
                pr.main()
            entry = json.loads((Path(cwd) / ".local" / "progress.json").read_text(encoding="utf-8"))["sessions"]["sess-field"]
            self.assertEqual(entry["last_action"], "来自 payload 字段")

    def test_falls_back_to_transcript_when_field_missing(self):
        # 老版本 Claude Code 没有这个字段时，退回解析 transcript。
        transcript = _write_transcript([_assistant("退路解析出来的\nAWAITING: 无")])
        self.addCleanup(lambda: Path(transcript).unlink(missing_ok=True))
        with tempfile.TemporaryDirectory() as cwd:
            payload = {
                "session_id": "sess-fallback",
                "transcript_path": transcript,
                "cwd": cwd,
                "hook_event_name": "Stop",
            }
            with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps(payload))), \
                 mock.patch.object(pr, "_find_task", return_value=None):
                pr.main()
            entry = json.loads((Path(cwd) / ".local" / "progress.json").read_text(encoding="utf-8"))["sessions"]["sess-fallback"]
            self.assertEqual(entry["last_action"], "退路解析出来的")


class TestMainEndToEnd(unittest.TestCase):
    def test_full_flow_writes_progress_json(self):
        transcript = _write_transcript([_assistant("干完活了\nAWAITING: 无")])
        self.addCleanup(lambda: Path(transcript).unlink(missing_ok=True))
        with tempfile.TemporaryDirectory() as cwd:
            payload = {
                "session_id": "sess-xyz",
                "transcript_path": transcript,
                "cwd": cwd,
                "permission_mode": "default",
                "hook_event_name": "Stop",
            }
            with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps(payload))), \
                 mock.patch.object(pr, "_find_task", return_value=None):
                pr.main()
            data = json.loads((Path(cwd) / ".local" / "progress.json").read_text(encoding="utf-8"))
            entry = data["sessions"]["sess-xyz"]
            self.assertEqual(entry["last_action"], "干完活了")
            self.assertEqual(entry["awaiting"], "")
            self.assertEqual(entry["state"], "running")
            self.assertEqual(entry["state_source"], "inferred")
            self.assertIsNone(entry["task_id"])

    def test_full_flow_with_ledger_match(self):
        transcript = _write_transcript([_assistant("等确认\nAWAITING: 等用户拍板")])
        self.addCleanup(lambda: Path(transcript).unlink(missing_ok=True))
        with tempfile.TemporaryDirectory() as cwd:
            payload = {
                "session_id": "sess-xyz",
                "transcript_path": transcript,
                "cwd": cwd,
                "hook_event_name": "Stop",
            }
            task = {"id": 4, "title": "会话进度上报", "state": "open"}
            with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps(payload))), \
                 mock.patch.object(pr, "_find_task", return_value=task):
                pr.main()
            entry = json.loads((Path(cwd) / ".local" / "progress.json").read_text(encoding="utf-8"))["sessions"]["sess-xyz"]
            self.assertEqual(entry["task_id"], 4)
            self.assertEqual(entry["title"], "会话进度上报")
            self.assertEqual(entry["state"], "open")
            self.assertEqual(entry["state_source"], "ledger")

    def test_no_assistant_message_skips_write_without_clobbering_existing(self):
        """同一次 -p 调用可能触发 2 次 Stop：第一次 transcript 已完整写入
        assistant 回复，第二次（或反过来）读到还没 flush 完整、没有 assistant
        消息的半成品——这次必须整轮跳过，不能用空值覆盖已经写好的正确记录。"""
        good_transcript = _write_transcript([_assistant("干完活了\nAWAITING: 无")])
        half_transcript = _write_transcript([{"type": "user", "message": {"content": "hi"}}])
        self.addCleanup(lambda: Path(good_transcript).unlink(missing_ok=True))
        self.addCleanup(lambda: Path(half_transcript).unlink(missing_ok=True))
        with tempfile.TemporaryDirectory() as cwd:
            def _run(transcript_path):
                payload = {
                    "session_id": "sess-race",
                    "transcript_path": transcript_path,
                    "cwd": cwd,
                    "hook_event_name": "Stop",
                }
                with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps(payload))), \
                     mock.patch.object(pr, "_find_task", return_value=None):
                    pr.main()

            _run(good_transcript)
            _run(half_transcript)  # 后一次触发读到半成品，不该覆盖前一次的正确记录
            entry = json.loads((Path(cwd) / ".local" / "progress.json").read_text(encoding="utf-8"))["sessions"]["sess-race"]
            self.assertEqual(entry["last_action"], "干完活了")


class TestMainFailsSafely(unittest.TestCase):
    def test_bad_stdin_json_no_crash_no_output(self):
        buf = io.StringIO()
        with mock.patch.object(pr.sys, "stdin", io.StringIO("not json")), \
             mock.patch.object(pr.sys, "stderr", buf):
            pr.main()  # 不应抛异常

    def test_missing_fields_no_crash(self):
        buf = io.StringIO()
        with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps({"hook_event_name": "Stop"}))), \
             mock.patch.object(pr.sys, "stderr", buf):
            pr.main()

    def test_missing_transcript_file_no_crash_no_write(self):
        with tempfile.TemporaryDirectory() as cwd:
            payload = {
                "session_id": "sess-missing",
                "transcript_path": "/no/such/transcript.jsonl",
                "cwd": cwd,
                "hook_event_name": "Stop",
            }
            buf = io.StringIO()
            with mock.patch.object(pr.sys, "stdin", io.StringIO(json.dumps(payload))), \
                 mock.patch.object(pr.sys, "stderr", buf):
                pr.main()
            self.assertFalse((Path(cwd) / ".local" / "progress.json").exists())


if __name__ == "__main__":
    unittest.main()
