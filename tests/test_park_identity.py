"""park_identity：从记录自己的身份行读 session/cwd，核对与采集模型档位。记录文件全在 TEMP。"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from tower_app.features.sessions import session_identity as pid


class RecordCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(os.path.realpath(tmp.name))

    def record(self, rows, name="r.jsonl"):
        path = self.dir / name
        path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n")
        return path


CLAUDE = [{"type": "user", "parentUuid": None, "sessionId": "S-claude", "cwd": "/w/a", "uuid": "u1"},
          {"type": "agent-setting", "agentSetting": "zongguan", "sessionId": "S-claude"},
          {"type": "assistant", "sessionId": "S-claude", "cwd": "/w/a", "effort": "high",
           "message": {"model": "claude-opus-5-5"}}]
PI = [{"type": "session", "id": "S-pi", "cwd": "/w/pi"},
      {"type": "model_change", "provider": "deepseek", "modelId": "ds-v4"},
      {"type": "thinking_level_change", "thinkingLevel": "medium"},
      {"type": "message", "id": "msg-1", "message": {"role": "user"}}]
CODEX = [{"type": "session_meta", "payload": {"id": "S-codex", "cwd": "/w/cx", "model_provider": "openai"}},
         {"type": "turn_context", "payload": {"model": "gpt-6.1-sol",
                                              "collaboration_mode": {"settings": {"reasoning_effort": "medium"}}}}]


class IdentityTest(RecordCase):
    def test_identity_per_runtime(self):
        cases = [(CLAUDE, "claude", "S-claude", "/w/a"), (PI, "pi", "S-pi", "/w/pi"),
                 (CODEX, "codex", "S-codex", "/w/cx")]
        for rows, runtime, session, cwd in cases:
            with self.subTest(runtime=runtime):
                got = pid.identity(self.record(rows, runtime + ".jsonl"))
                self.assertEqual((got["runtime"], got["session"], got["cwd"]), (runtime, session, cwd))
                self.assertFalse(got["truncated"])

    def test_pi_session_id_is_not_taken_from_message_rows(self):
        rows = [{"type": "message", "id": "msg-0"}, *PI]
        self.assertEqual(pid.identity(self.record(rows), "pi")["session"], "S-pi")

    def test_unreadable_or_empty_record_yields_empty_values(self):
        got = pid.identity(self.dir / "missing.jsonl", "claude")
        self.assertEqual((got["session"], got["cwd"], got["cwds"]), ("", "", []))
        self.assertEqual(pid.identity(self.record(["not json", ""]), "claude")["session"], "")

    def test_cwds_collected_unique_in_order(self):
        rows = [{"sessionId": "s", "cwd": "/a"}, {"cwd": "/b"}, {"cwd": "/a"}, {"cwd": "  "}]
        self.assertEqual(pid.identity(self.record(rows), "claude")["cwds"], ["/a", "/b"])

    def test_head_limit_marks_truncated(self):
        rows = [{"sessionId": "s", "cwd": "/a"}] + [{"type": "x", "pad": "y" * 100}] * 20
        path = self.record(rows)
        got, cut = pid._head_rows(path, limit=200)
        self.assertTrue(cut)
        self.assertEqual(got[0]["sessionId"], "s")
        self.assertFalse(pid._head_rows(path, limit=10 ** 6)[1])


class CheckIdentityTest(RecordCase):
    def setUp(self):
        super().setUp()
        self.path = self.record(CLAUDE)

    def test_ok_when_session_runtime_and_cwd_agree(self):
        self.assertEqual(pid.check_identity(self.path, "S-claude", "/w/a", "claude"), (True, ""))

    def test_missing_pieces_are_rejected(self):
        self.assertFalse(pid.check_identity(self.path, "")[0])
        self.assertIn("解析不到", pid.check_identity("", "S-claude")[1])
        empty = self.record([{"type": "user"}], "e.jsonl")
        self.assertIn("读不出会话 id", pid.check_identity(empty, "S-claude")[1])

    def test_mismatches_name_both_sides(self):
        ok, why = pid.check_identity(self.path, "S-other", "", "claude")
        self.assertFalse(ok)
        self.assertIn("S-claude", why)
        self.assertIn("S-other", why)
        # 传错 runtime 也必须被拒（当前走「读不出会话 id」；「运行时不一致」分支因 identity 按传入 runtime 读而不可达）
        self.assertFalse(pid.check_identity(self.path, "S-claude", "", "codex")[0])
        self.assertIn("工作目录不一致", pid.check_identity(self.path, "S-claude", "/elsewhere", "claude")[1])

    def test_cwd_compared_by_realpath(self):
        link = self.dir / "link"
        link.symlink_to("/w")  # /w 不存在也不影响 realpath 的字面解析
        rec = self.record([{"sessionId": "s", "cwd": str(link / "a"), "parentUuid": None}], "l.jsonl")
        self.assertTrue(pid.check_identity(rec, "s", "/w/a", "claude")[0])


class CaptureTest(RecordCase):
    def test_capture_per_runtime(self):
        got = pid.capture(self.record(CLAUDE))
        self.assertEqual((got["runtime"], got["model"], got["effort"], got["role"]),
                         ("claude", "claude-opus-5-5", "high", "zongguan"))
        got = pid.capture(self.record(PI, "p.jsonl"))
        self.assertEqual((got["provider"], got["model"], got["effort"]), ("deepseek", "ds-v4", "medium"))
        got = pid.capture(self.record(CODEX, "c.jsonl"))
        self.assertEqual((got["provider"], got["model"], got["effort"]), ("openai", "gpt-6.1-sol", "medium"))

    def test_missing_fields_say_not_recorded_instead_of_defaulting(self):
        got = pid.capture(self.record([{"type": "user", "parentUuid": None}]))
        self.assertEqual((got["model"], got["effort"], got["role"]), ("未记录", "未记录", "未配置"))
        gone = pid.capture(self.dir / "nope.jsonl", "claude")
        self.assertEqual((gone["model"], gone["effort"]), ("未记录", "未记录"))

    def test_sidechain_rows_do_not_leak_subagent_model(self):
        rows = [{"type": "assistant", "isSidechain": True, "message": {"model": "sub-model"}, "effort": "low"},
                {"type": "assistant", "message": {"model": "main-model"}, "parentUuid": None}]
        self.assertEqual(pid.capture(self.record(rows))["model"], "main-model")

    def test_first_value_wins(self):
        rows = [{"type": "assistant", "message": {"model": "first"}, "parentUuid": None},
                {"type": "assistant", "message": {"model": "second"}}]
        self.assertEqual(pid.capture(self.record(rows))["model"], "first")


if __name__ == "__main__":
    unittest.main()
