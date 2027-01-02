"""一键接管的资格证据与回执：四种运行时各按自己的记录形状判，取不到就拒（不猜默认值）。

核的事：Claude/Codex/Pi 复用停车场判据并补模型档位；Agy 单独判空闲与模型；OpenCode 一律拒；
总管识别只认精确名字；接管回执只认新会话自己写的整行（用户消息、引用示例都不算）。
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tower_plugins.handover.handover_ack as handover_ack
import tower_plugins.handover.handover_evidence as evidence
import tower_plugins.handover.handover_state as handover_state

SID = "6f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f"


def claude(kind, blocks, **extra):
    return {"type": kind, "message": {"role": kind, "content": blocks}, **extra}


class Env(unittest.TestCase):
    """记录文件放在临时目录；Agy 的 home 也指过去，绝不碰真实 ~/.gemini。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.agy = self.dir / "agy"
        p = mock.patch.dict(os.environ, {"TOWER_AGY_HOME": str(self.agy)})
        p.start()
        self.addCleanup(p.stop)

    def write(self, name, rows):
        path = self.dir / name
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        return str(path)

    def agy_write(self, rows):
        """按 agy 自己的目录形状落一份 transcript_full.jsonl。"""
        path = self.agy / "brain" / SID / ".system_generated" / "logs" / "transcript_full.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        return str(path)


def agy_step(index, kind, source, **fields):
    return {"step_index": index, "type": kind, "source": source, "created_at": "2026-11-13T10:00:00Z", **fields}


class TestClaudeEvidence(Env):
    def test_idle_session_is_eligible_with_model_and_effort(self):
        path = self.write("c.jsonl", [
            {"type": "agent-setting", "agentSetting": ""},
            claude("assistant", [{"type": "text", "text": "好"}], effort="high",
                   message={"role": "assistant", "content": [{"type": "text", "text": "好"}], "model": "opus"},
                   sessionId="sess-1", cwd=str(self.dir)),
        ])
        got = evidence.check({"transcript": path, "runtime": "claude"})
        self.assertEqual(got["verdict"], "ok", got)
        self.assertEqual((got["model"], got["effort"]), ("opus", "high"))
        self.assertEqual(evidence.model_effort({"transcript": path, "runtime": "claude"}),
                         {"model": "opus", "effort": "high"})

    def test_pending_tool_call_refuses(self):
        path = self.write("c.jsonl", [
            claude("assistant", [{"type": "tool_use", "id": "a"}]),
            claude("user", [{"type": "tool_result", "tool_use_id": "a"}]),
            claude("assistant", [{"type": "tool_use", "id": "b"}]),
        ])
        got = evidence.check({"transcript": path, "runtime": "claude"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertIn("未结束的内部子任务", got["reason"])

    def test_missing_model_is_reported_as_not_recorded(self):
        path = self.write("c.jsonl", [claude("assistant", [{"type": "text", "text": "嗨"}])])
        got = evidence.check({"transcript": path, "runtime": "claude"})
        self.assertEqual(got["verdict"], "ok", got)
        self.assertEqual(got["model"], "")  # 空就是空，不补默认模型
        self.assertEqual(evidence.model_effort({"transcript": path, "runtime": "claude"})["effort"], "")

    def test_unreadable_record_is_refused_not_ok(self):
        got = evidence.check({"transcript": str(self.dir / "missing.jsonl"), "runtime": "claude"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertIn("证据不足", got["reason"])

    def test_runtime_mismatch_is_refused(self):
        path = self.write("p.jsonl", [{"type": "session", "id": "s"}, {"type": "model_change"}])
        got = evidence.check({"transcript": path, "runtime": "claude"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertIn("运行人不一致", got["reason"])

    def test_pi_and_codex_are_supported(self):
        pi = self.write("pi.jsonl", [{"type": "session", "id": "s1"}, {"type": "model_change",
                                                                     "provider": "anthropic", "modelId": "gpt-5"}])
        got = evidence.check({"transcript": pi, "runtime": "pi"})
        self.assertEqual(got["verdict"], "ok", got)
        self.assertEqual(got["model"], "gpt-5")
        self.assertEqual(got["effort"], "")


class TestUnsupported(Env):
    def test_opencode_is_refused_with_its_own_reason(self):
        got = evidence.check({"transcript": "", "runtime": "opencode"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertEqual(got["reason"], evidence.OPENCODE_WHY)
        self.assertEqual((got["model"], got["effort"]), ("", ""))

    def test_unknown_runtime_gives_its_name(self):
        got = evidence.check({"transcript": "", "runtime": ""})
        self.assertEqual(got["verdict"], "refuse")
        self.assertIn("未记录", got["reason"])


class TestAgyEvidence(Env):
    def test_idle_agy_reports_model_and_split_effort(self):
        path = self.agy_write([
            agy_step(0, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>改个 bug</USER_REQUEST>"),
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="好的", model="gemini-4-neon-high", tool_calls=[]),
            agy_step(2, "GENERIC", "MODEL", content="done"),
        ])
        got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "ok", got)
        self.assertEqual((got["model"], got["effort"]), ("gemini-4-neon-high", "high"))
        self.assertEqual(got["pending_calls"], 0)
        self.assertFalse(got["background"])
        self.assertEqual(evidence.agy_path(SID), path)

    def test_unpaired_tool_call_refuses(self):
        path = self.agy_write([
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="跑一下", model="gemini-4-neon-high",
                     tool_calls=[{"name": "run_command", "args": {"CommandLine": "ls"}}]),
        ])
        got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertEqual(got["pending_calls"], 1)
        self.assertIn("未结束的内部子任务", got["reason"])

    def test_agy_identity_is_its_own_folder(self):
        """Agy 记录里没有会话号，以前一律判「读不出会话 id」，Gemini 会话永远接管不了。"""
        path = self.agy_write([agy_step(1, "PLANNER_RESPONSE", "MODEL", content="好的", model="gemini-4-neon-high", tool_calls=[])])
        pane = {"id": "w1:p1", "sid": SID, "agent": "agy", "cwd": str(self.dir)}
        live = self.enterContext(mock.patch.object(evidence, "agy_live", return_value=SID))
        self.assertEqual(handover_state._record_now(pane, path), {"identity_error": ""})
        for now in ("", "窗口里已经是另一条"):   # 台账停在旧会话：别拿旧记录判忙闲、判模型
            live.return_value = now
            self.assertIn("对不上", handover_state._record_now(pane, path)["identity_error"])
        live.return_value = SID
        other = SID[:-1] + ("0" if SID[-1] != "0" else "1")
        for bad in ({**pane, "sid": other}, {**pane, "sid": ""}):
            self.assertTrue(handover_state._record_now(bad, path)["identity_error"])
        self.assertTrue(handover_state._record_now(pane, "")["identity_error"])
        meta = self.agy / "cache" / "conversation_metadata.json"
        meta.parent.mkdir(parents=True)
        for folder, ok in ((self.dir, True), (self.dir / "别处", False)):
            meta.write_text(json.dumps({"conversations": {SID: {"summary": {"WorkspaceURIs": [folder.as_uri()]}}}}))
            os.utime(meta, (1, 1 + ok))
            self.assertEqual(not handover_state._record_now(pane, path)["identity_error"], ok)

    def test_agy_without_model_is_refused(self):
        path = self.agy_write([agy_step(1, "PLANNER_RESPONSE", "MODEL", content="好的", tool_calls=[])])
        got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertIn("没有模型", got["reason"])
        self.assertEqual(got["model"], "")

    def test_missing_record_is_not_treated_as_idle(self):
        got = evidence.check({"transcript": str(self.agy / "nope.jsonl"), "runtime": "agy"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertEqual(got["reason"], evidence.AgyBusy)
        self.assertIsNone(got["pending_calls"])

    def test_truncated_tail_with_dangling_call_is_refused(self):
        """只读到尾部时首行是半行：不能因「尾部没看到悬空」就判空闲。"""
        path = self.agy_write([
            agy_step(0, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>改个 bug</USER_REQUEST>"),
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="跑一下", model="gemini-4-neon-high",
                     tool_calls=[{"name": "run_command", "args": {"CommandLine": "ls"}}]),
        ])
        with mock.patch.object(evidence, "TAIL", 40):
            got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertEqual(got["reason"], evidence.AgyCut)

    def test_truncated_tail_on_clean_line_boundary_is_ok(self):
        path = self.agy_write([
            agy_step(0, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>改个 bug</USER_REQUEST>"),
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="好的", model="gemini-4-neon-high",
                     tool_calls=[{"name": "run_command", "args": {"CommandLine": "ls"}}]),
            agy_step(2, "GENERIC", "MODEL", content="Created At: x\nCompleted At: y\nfile.txt"),
        ])
        raw = Path(path).read_bytes()
        tail = len(raw) - raw.index(b"\n") - 1  # 刚好从第二条记录的开头读：边界干净，调用都有结果
        with mock.patch.object(evidence, "TAIL", tail):
            got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "ok", got)
        self.assertEqual(got["pending_calls"], 0)

    def test_tail_landing_mid_line_is_refused(self):
        """窗口从半行开始时看不见首条记录：即便尾部看起来无悬空，也不得判空闲。"""
        path = self.agy_write([
            agy_step(0, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>改个 bug</USER_REQUEST>"),
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="好的", model="gemini-4-neon-high", tool_calls=[]),
        ])
        with mock.patch.object(evidence, "TAIL", 40):
            got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "refuse")
        self.assertEqual(got["reason"], evidence.AgyCut)

    def test_full_read_is_not_flagged_as_cut(self):
        path = self.agy_write([
            agy_step(0, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>改个 bug</USER_REQUEST>"),
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="好的", model="gemini-4-neon-high", tool_calls=[]),
        ])
        got = evidence.check({"transcript": path, "runtime": "agy"})
        self.assertEqual(got["verdict"], "ok", got)

    def test_agy_texts_reads_assistant_blocks_only(self):
        path = self.agy_write([
            agy_step(0, "USER_INPUT", "USER_EXPLICIT", content="<USER_REQUEST>记住 HANDOVER-ACK 1</USER_REQUEST>"),
            agy_step(1, "PLANNER_RESPONSE", "MODEL", content="HANDOVER-ACK gen1:abc:", tool_calls=[]),
        ])
        texts = evidence.agy_texts(path)
        self.assertEqual(texts, ["HANDOVER-ACK gen1:abc:"])
        self.assertNotIn("记住 HANDOVER-ACK 1", "".join(texts))


class TestHub(Env):
    def test_exact_names_only(self):
        self.assertTrue(evidence.is_hub("工作总管"))
        self.assertTrue(evidence.is_hub("想法总管"))
        self.assertTrue(evidence.is_hub("#3 工作总管"))
        self.assertFalse(evidence.is_hub("工作总管助理"))
        self.assertFalse(evidence.is_hub("总管"))
        self.assertFalse(evidence.is_hub(""))

    def test_label_and_unknown(self):
        self.assertEqual(evidence.hub_label("个人总管"), "个人总管")
        self.assertEqual(evidence.hub_label("想法总管"), "个人总管")
        self.assertEqual(evidence.hub_label("货代规则修复"), "")


class TestAck(Env):
    def job(self, **extra):
        job = {"generation": "gen1", "nonce": "n0nce", "doc": {"body_sha256": "a" * 64}}
        job.update(extra)
        return job

    def test_marker_shape_is_generation_sha_prefix_nonce(self):
        marker = handover_ack.make("gen1", "b" * 64, "dead")
        self.assertEqual(marker, "HANDOVER-ACK gen1:" + "b" * 12 + ":dead")
        with self.assertRaises(ValueError):
            handover_ack.make("", "b" * 64)

    def test_marker_of_needs_both_generation_and_hash(self):
        self.assertEqual(handover_ack.marker_of(self.job()),
                         "HANDOVER-ACK gen1:" + "a" * 12 + ":n0nce")
        self.assertEqual(handover_ack.marker_of({}), "")
        self.assertEqual(handover_ack.marker_of({"generation": "gen1"}), "")

    def test_prompt_line_asks_for_the_line_alone(self):
        line = handover_ack.prompt_line("HANDOVER-ACK gen1:x:y")
        self.assertIn("独立一行", line)
        self.assertIn("HANDOVER-ACK gen1:x:y", line)

    def test_found_only_on_an_exact_assistant_line(self):
        marker = "HANDOVER-ACK gen1:" + "a" * 12 + ":n0nce"
        ok = self.write("new.jsonl", [claude("assistant", [{"type": "text", "text": "收到\n" + marker + "\n"}])])
        self.assertTrue(handover_ack.found(ok, marker))
        quoted = self.write("q.jsonl", [claude("assistant", [{"type": "text", "text": "我会回 " + marker}])])
        self.assertFalse(handover_ack.found(quoted, marker), "同一行夹了别的字不算")
        as_user = self.write("u.jsonl", [claude("user", [{"type": "text", "text": marker}])])
        self.assertFalse(handover_ack.found(as_user, marker), "用户消息不算")
        side = self.write("s.jsonl", [dict(claude("assistant", [{"type": "text", "text": marker}]), isSidechain=True)])
        self.assertFalse(handover_ack.found(side, marker), "sidechain 不算")

    def test_found_on_agy_record(self):
        marker = "HANDOVER-ACK gen1:" + "a" * 12 + ":n0nce"
        path = self.agy_write([agy_step(1, "PLANNER_RESPONSE", "MODEL", content=marker, tool_calls=[])])
        self.assertTrue(handover_ack.found(path, marker, "agy"))
        other = self.agy_write([agy_step(1, "PLANNER_RESPONSE", "MODEL", content="还没读", tool_calls=[])])
        self.assertFalse(handover_ack.found(other, marker, "agy"))

    def test_wait_is_bounded_and_picks_up_a_late_line(self):
        marker = "HANDOVER-ACK gen1:" + "a" * 12 + ":n0nce"
        path = self.write("late.jsonl", [])
        self.assertFalse(handover_ack.wait(path, marker, timeout=0, interval=0))
        self.assertTrue(handover_ack.wait(path, marker, timeout=0, interval=0) is False)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(claude("assistant", [{"type": "text", "text": marker}])) + "\n")
        self.assertTrue(handover_ack.wait(path, marker, timeout=0.5, interval=0.01))

    def test_empty_marker_never_matches(self):
        path = self.write("x.jsonl", [claude("assistant", [{"type": "text", "text": ""}])])
        self.assertFalse(handover_ack.found(path, ""))
        self.assertFalse(handover_ack.found("", "HANDOVER-ACK gen1:x:y"))


if __name__ == "__main__":
    unittest.main()
