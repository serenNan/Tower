"""空闲判定：只认真实用户/助手/工具活动，系统摘要与伪用户摘要不算；读不清就跳过。
所有 herdr 调用均 mock，transcript 只在临时目录里造。"""
import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import resident_restart as restart
from tests import resident_table  # noqa: F401  装上编的三台
import tower_app.features.sessions.resident.resident_restart_activity as activity
import tower_app.features.sessions.resident.resident_restart_runtime as runtime
from tests.test_resident_restart import sample

WINDOW = 300


def stamp(iso):
    return activity.to_epoch(iso)


def user(text, iso="2026-12-02T10:00:00Z", **extra):
    return {"type": "user", "timestamp": iso,
            "message": {"role": "user", "content": [{"type": "text", "text": text}]},
            **extra}


def assistant(text, iso="2026-12-02T10:00:00Z", **extra):
    return {"type": "assistant", "timestamp": iso,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
            **extra}


def tool_result(iso="2026-12-02T10:00:00Z"):
    return {"type": "user", "timestamp": iso, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "sid.jsonl"

    def write(self, *entries, raw=None):
        if raw is not None:
            self.path.write_text(raw, encoding="utf-8")
        else:
            self.path.write_text(
                "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries) + "\n",
                encoding="utf-8")
        return self.path

    def test_real_user_and_assistant_and_tool_activity_all_count(self):
        cases = {
            "user": user("在吗", "2026-12-02T10:00:00Z"),
            "assistant": assistant("写完了", "2026-12-02T10:00:00Z"),
            "tool": tool_result("2026-12-02T10:00:00Z"),
        }
        for name, entry in cases.items():
            with self.subTest(kind=name):
                self.write(entry)
                self.assertEqual(activity.last_activity(self.path), stamp("2026-12-02T10:00:00Z"))

    def test_latest_real_activity_wins_over_summaries_written_after_it(self):
        # 现场症状：会话早已空闲，系统摘要/压缩边界却不断写文件，mtime 一直很新。
        self.write(user("终于弄完了", "2026-12-02T09:00:00Z"),
                   assistant("收工", "2026-12-02T09:05:00Z"),
                   {"type": "system", "subtype": "compact_boundary",
                    "timestamp": "2026-12-02T11:00:00Z"},
                   {"type": "user", "isCompactSummary": True,
                    "timestamp": "2026-12-02T11:30:00Z",
                    "message": {"role": "user", "content": "This session is being continued..."}},
                   user("会话已自动压缩，以下是摘要", "2026-12-02T12:00:00Z", isMeta=True))
        self.assertEqual(activity.last_activity(self.path), stamp("2026-12-02T09:05:00Z"))

    def test_only_summaries_and_system_entries_means_no_activity_at_all(self):
        self.write({"type": "system", "subtype": "compact_boundary",
                    "timestamp": "2026-12-02T11:00:00Z"},
                   {"type": "user", "isCompactSummary": True,
                    "timestamp": "2026-12-02T11:30:00Z",
                    "message": {"role": "user", "content": "摘要"}},
                   user("<system-reminder>自动注入，不是人说的话</system-reminder>",
                        "2026-12-02T12:00:00Z", isMeta=True),
                   {"type": "summary", "timestamp": "2026-12-02T12:10:00Z",
                    "summary": "本次会话做了什么"})
        self.assertIsNone(activity.last_activity(self.path))

    def test_corrupt_or_missing_file_is_unreadable_not_activity(self):
        self.write(raw="{not json}\n\u0000garbage\n")
        self.assertIsNone(activity.last_activity(self.path))
        self.assertIsNone(activity.last_activity(Path(self.directory.name) / "missing.jsonl"))
        self.assertIsNone(activity.last_activity(Path(self.directory.name)))

    def test_real_activity_without_timestamp_never_falls_back_to_an_older_entry(self):
        # 最新那一条确实是人的活动，但时间读不出：不能拿更早的活动冒充「刚才很闲」。
        self.write(assistant("早上收工", "2026-12-02T09:00:00Z"),
                   {"type": "assistant", "timestamp": "昨天",
                    "message": {"role": "assistant", "content": [
                        {"type": "text", "text": "刚刚又干了活"}]}})
        self.assertIsNone(activity.last_activity(self.path))

    def test_broken_tail_never_falls_back_to_an_older_entry(self):
        # 尾部正在写入（半行 JSON）时，屏幕上的活动可能比文件里的旧条目新很多。
        self.write(assistant("早上收工", "2026-12-02T09:00:00Z"),
                   raw=None)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write('{"type": "assistant", "timestamp": "2026-12-02T12:00')
        self.assertIsNone(activity.last_activity(self.path))

    def test_attachment_only_user_content_counts_as_activity(self):
        self.write({"type": "user", "timestamp": "2026-12-02T10:00:00Z",
                    "message": {"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "data": "AA"}}]}})
        self.assertEqual(activity.last_activity(self.path), stamp("2026-12-02T10:00:00Z"))

    def test_huge_summary_wall_is_walked_back_to_the_real_activity(self):
        # 压缩摘要可能占满整个固定尾窗：要按块往前回溯，不能当作「没有活动」。
        wall = [{"type": "system", "subtype": "compact_boundary",
                 "timestamp": "2026-12-02T11:00:00Z",
                 "content": "摘" * 100_000} for _ in range(20)]
        self.write(assistant("真正的收工", "2026-12-02T09:00:00Z"), *wall)
        self.assertGreater(self.path.stat().st_size, activity.TAIL_BYTES)
        self.assertEqual(activity.last_activity(self.path), stamp("2026-12-02T09:00:00Z"))

    def test_summary_wall_with_a_timestampless_activity_is_unreadable(self):
        wall = [{"type": "system", "subtype": "compact_boundary",
                 "timestamp": "2026-12-02T11:00:00Z",
                 "content": "摘" * 100_000} for _ in range(20)]
        self.write({"type": "assistant", "message": {
            "role": "assistant", "content": [{"type": "text", "text": "没时间戳的活动"}]}},
            *wall)
        self.assertIsNone(activity.last_activity(self.path))

    def test_empty_message_is_not_activity(self):
        self.write({"type": "assistant", "timestamp": "2026-12-02T10:00:00Z",
                    "message": {"role": "assistant", "content": [{"type": "text", "text": "  "}]}})
        self.assertIsNone(activity.last_activity(self.path))


class SkipReasonTests(unittest.TestCase):
    """skip_reason 用真实活动而不是文件 mtime。"""

    def test_fresh_system_summary_does_not_keep_an_idle_session_skipped(self):
        data = sample(now=10_000)
        data["modified"] = 9_999  # mtime 很新，但那是摘要写的
        data["active"] = 9_000    # 真实活动是 1000 秒前
        self.assertEqual(restart.skip_reason(data, 10_000), "")

    def test_real_recent_activity_still_skips(self):
        for active in (9_700, 9_999, 10_001):
            with self.subTest(active=active):
                data = sample(now=10_000)
                data["modified"] = active
                data["active"] = active
                self.assertIn("transcript", restart.skip_reason(data, 10_000))

    def test_unreadable_activity_skips_instead_of_assuming_idle(self):
        data = sample(now=10_000)
        data["active"] = None
        self.assertIn("读不清", restart.skip_reason(data, 10_000))

    def test_window_is_still_five_minutes(self):
        data = sample(now=10_000)
        data["modified"] = 10_000 - WINDOW
        data["active"] = 10_000 - WINDOW
        self.assertIn("transcript", restart.skip_reason(data, 10_000))
        data["active"] = 10_000 - WINDOW - 1
        self.assertEqual(restart.skip_reason(data, 10_000), "")


class SnapshotActivityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.system = runtime.System(self.root)

    def snapshot(self, transcript):
        agent = sample()["agent"] | {"agent": "claude"}
        board = self.root / ".local/board-status"
        board.mkdir(parents=True, exist_ok=True)
        (board / "old-sid.json").write_text(json.dumps({
            "session_id": "old-sid", "state": "待命", "awaiting": "无",
            "transcript": str(transcript)}), encoding="utf-8")
        self.system.call = Mock(side_effect=[{"agent": agent}, {
            "process_info": {"foreground_processes": [sample()["process"]]}}])
        return self.system.snapshot(restart.RESIDENTS[0])

    def test_snapshot_carries_real_activity_next_to_mtime(self):
        transcript = self.root / "old-sid.jsonl"
        transcript.write_text(json.dumps(
            assistant("收工", "2026-12-02T09:05:00Z")) + "\n", encoding="utf-8")
        data = self.snapshot(transcript)
        self.assertEqual(data["modified"], transcript.stat().st_mtime)
        self.assertEqual(data["active"], stamp("2026-12-02T09:05:00Z"))

    def test_snapshot_reports_unreadable_activity_as_none(self):
        transcript = self.root / "old-sid.jsonl"
        transcript.write_text("{broken\n", encoding="utf-8")
        self.assertIsNone(self.snapshot(transcript)["active"])


class HandoffRecheckTests(unittest.TestCase):
    """发交接提示前复核：活动读不清就不发。"""

    def setUp(self):
        self.system = Mock(root=Path("/repo"))
        self.data = sample(now=10_000)
        self.data["active"] = 9_000
        self.system.snapshot.return_value = self.data
        self.system.time.return_value = 10_000

    def test_recheck_before_handoff_blocks_when_activity_is_unreadable(self):
        blind = deepcopy(self.data)
        blind["active"] = None
        self.system.snapshot.return_value = blind
        with self.assertRaisesRegex(ValueError, "读不清"):
            restart.request_handoff(self.system, restart.RESIDENTS[0], self.data,
                                    Path("/repo/.local/handoff/部署台-接管.md"))
        self.system.prompt.assert_not_called()

    def test_recheck_before_handoff_blocks_when_activity_became_recent(self):
        busy = deepcopy(self.data)
        busy["active"] = 9_999
        self.system.snapshot.return_value = busy
        with self.assertRaisesRegex(ValueError, "transcript"):
            restart.request_handoff(self.system, restart.RESIDENTS[0], self.data,
                                    Path("/repo/.local/handoff/部署台-接管.md"))
        self.system.prompt.assert_not_called()

    def test_idle_recheck_sends_the_handoff_request(self):
        restart.request_handoff(self.system, restart.RESIDENTS[0], self.data,
                                Path("/repo/.local/handoff/部署台-接管.md"))
        self.system.prompt.assert_called_once()


if __name__ == "__main__":
    unittest.main()
