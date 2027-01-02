"""board_status 单测：临时目录造假 transcript。"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import claude_models_env as cenv

setUpModule = cenv.module(("claude-none-1",))  # 价目缓存里没有这些模型：走内置价

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
_spec = importlib.util.spec_from_file_location("board_status", SD / "board_status.py")
bs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bs)
sys.modules["board_status"] = bs  # 让 board_status_opencode 复用同一个模块对象

OPUS = "claude-opus-5-5"


def line(mid, text=None, model=OPUS, usage=None, kind="assistant"):
    content = [{"type": "text", "text": text}] if text else [{"type": "tool_use", "name": "x"}]
    msg = {"id": mid, "model": model, "content": content}
    if usage is not None:
        msg["usage"] = usage
    return json.dumps({"type": kind, "message": msg}, ensure_ascii=False) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.tp = self.root / "proj" / "sid1.jsonl"
        self.tp.parent.mkdir()
        self.sd = self.root / "status"
        p = mock.patch.dict(os.environ, {"TOWER_BOARD_STATUS_DIR": str(self.sd)})
        p.start()
        self.addCleanup(p.stop)
        k = mock.patch.object(subprocess, "Popen")
        self.popen = k.start()
        self.addCleanup(k.stop)

    def run_hook(self, stdin=None):
        ev = stdin if stdin is not None else json.dumps(
            {"session_id": "sid1", "transcript_path": str(self.tp), "cwd": "/x"})
        with mock.patch.object(sys, "stdin", io.StringIO(ev)):
            rc = bs.main([])
        f = self.sd / "sid1.json"
        return rc, json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


class TestCost(Base):
    def test_haiku_long_context_tier(self):
        short = {"input_tokens": 1000, "output_tokens": 1_000_000}
        long_ = {"input_tokens": 1000, "cache_read_input_tokens": 100_000, "output_tokens": 1_000_000}
        self.assertAlmostEqual(bs.cost_of("claude-haiku-5-5", short), 0.5 + 0.0001)
        self.assertAlmostEqual(bs.cost_of("claude-haiku-5-5", long_), 2.5 + 0.0005 + 0.005)

    def test_geo_us_multiplier(self):
        u = {"output_tokens": 1_000_000, "inference_geo": "us"}
        self.assertAlmostEqual(bs.cost_of("claude-opus-5-5", u), 22.0)

    def test_dedup_same_message_id(self):
        u = {"input_tokens": 1_000_000}
        self.tp.write_text(line("m1", usage=u) + line("m1", usage=u) + line("m2", usage=u))
        _, st = self.run_hook()
        self.assertAlmostEqual(st["cost_usd"], 8.0)  # 2 条 × $4

    def test_same_id_growing_output_takes_final(self):
        mk = lambda n: line("m1", usage={"output_tokens": n})
        self.tp.write_text(mk(10) + mk(1_000_000))
        self.run_hook()
        with open(self.tp, "a") as f:
            f.write(mk(1_000_000) + mk(2_000_000))
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 40.0)  # 2M × $20

    def test_cache_5m_1h_split(self):
        u = {"input_tokens": 1000, "output_tokens": 2000, "cache_read_input_tokens": 10_000,
             "cache_creation": {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": 50_000}}
        self.tp.write_text(line("m1", usage=u))
        _, st = self.run_hook()
        # (1000*4 + 2000*20 + 10000*0.2 + 100000*5 + 50000*8)/1e6
        self.assertAlmostEqual(st["cost_usd"], 0.946, places=4)
        self.assertAlmostEqual(st["by_model"][OPUS], 0.946, places=4)

    def test_cache_creation_total_fallback(self):
        self.tp.write_text(line("m1", usage={"cache_creation_input_tokens": 1_000_000}))
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 5.0)

    def test_unknown_model_unpriced(self):
        self.tp.write_text(line("m1", model="<synthetic>", usage={"input_tokens": 999}))
        _, st = self.run_hook()
        self.assertEqual((st["cost_usd"], st["unpriced_msgs"]), (0, 1))

    def test_bad_json_skipped(self):
        self.tp.write_text("{garbage\n" + line("m1", usage={"input_tokens": 1_000_000}))
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 4.0)

    def test_subagents_counted(self):
        self.tp.write_text(line("m1", usage={"input_tokens": 1_000_000}))
        sub = self.tp.with_suffix("") / "subagents"
        sub.mkdir(parents=True)
        (sub / "a.jsonl").write_text(line("s1", model="claude-sonnet-5-5", usage={"input_tokens": 1_000_000}))
        _, st = self.run_hook()
        self.assertAlmostEqual(st["cost_usd"], 6.0)


class TestIncremental(Base):
    def test_only_new_lines_and_partial_line(self):
        u = {"input_tokens": 1_000_000}
        self.tp.write_text(line("m1", usage=u))
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 4.0)
        full = line("m2", usage=u)
        with open(self.tp, "a") as f:
            f.write(full[:20])  # 半行
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 4.0)
        with open(self.tp, "a") as f:
            f.write(full[20:])
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 8.0)
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 8.0)  # 无新增不重复计

    def test_dedup_across_runs(self):
        u = {"input_tokens": 1_000_000}
        self.tp.write_text(line("m1", usage=u))
        self.run_hook()
        with open(self.tp, "a") as f:
            f.write(line("m1", usage=u))
        self.assertAlmostEqual(self.run_hook()[1]["cost_usd"], 4.0)


class TestText(Base):
    def test_awaiting_and_last_line(self):
        self.tp.write_text(line("m1", text="\n做完了\n⏺ AWAITING: 批 diff\n"))
        _, st = self.run_hook()
        self.assertEqual((st["last_line"], st["awaiting"]), ("做完了", "批 diff"))
        self.assertEqual((st["session_id"], st["cwd"]), ("sid1", "/x"))

    def test_awaiting_none_is_empty_and_keeps_old_without_text(self):
        self.tp.write_text(line("m1", text="好\nAWAITING: 无"))
        self.assertEqual(self.run_hook()[1]["awaiting"], "")
        self.tp.write_text(line("m1", text="好\nAWAITING: 无") + line("m2", text="等\nAWAITING: 要拍板"))
        self.assertEqual(self.run_hook()[1]["awaiting"], "要拍板")
        with open(self.tp, "a") as f:
            f.write(line("m3"))  # 只有 tool_use，保留旧值
        _, st = self.run_hook()
        self.assertEqual((st["last_line"], st["awaiting"]), ("等", "要拍板"))


class TestAwaitingAt(Base):
    def stamped(self, mid, text, ts):
        return json.dumps({"type": "assistant", "timestamp": ts, "message": {"id": mid, "model": OPUS, "content": [{"type": "text", "text": text}]}}) + "\n"

    def test_set_on_change_kept_when_same_cleared_on_none(self):
        self.tp.write_text(self.stamped("m1", "等\nAWAITING: 批 A", "2026-10-17T01:00:00.000Z"))
        at1 = self.run_hook()[1]["awaiting_at"]
        self.assertEqual(at1, bs.local_iso("2026-10-17T01:00:00.000Z"))  # 取消息自带的时间（转本地），不是现在
        self.assertRegex(at1, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        with open(self.tp, "a") as f:
            f.write(self.stamped("m2", "还等\nAWAITING: 批 A", "2026-10-18T01:00:00.000Z"))
        self.assertEqual(self.run_hook()[1]["awaiting_at"], at1)  # 文字没变，时间不动
        with open(self.tp, "a") as f:
            f.write(self.stamped("m3", "改问\nAWAITING: 批 B", "2026-10-19T01:00:00.000Z"))
        self.assertEqual(self.run_hook()[1]["awaiting_at"], bs.local_iso("2026-10-19T01:00:00.000Z"))
        with open(self.tp, "a") as f:
            f.write(self.stamped("m4", "好\nAWAITING: 无", "2026-10-20T01:00:00.000Z"))
        self.assertEqual(self.run_hook()[1]["awaiting_at"], "")

    def test_no_timestamp_uses_now(self):
        self.tp.write_text(line("m1", text="x\nAWAITING: 批"))
        self.assertRegex(self.run_hook()[1]["awaiting_at"], r"^\d{4}-")


class TestHook(Base):
    def test_hook_no_longer_rebuilds_old_board_page(self):
        self.tp.write_text(line("m1", usage={"input_tokens": 1}))
        self.assertEqual(self.run_hook()[0], 0)
        self.popen.assert_not_called()
        self.assertEqual([f.name for f in self.sd.iterdir()], ["sid1.json"])

    def test_refresh_saves_transcript_path(self):
        self.tp.write_text(line("m1", usage={"input_tokens": 1}))
        _, st = self.run_hook()
        self.assertEqual(st["transcript"], str(self.tp))


class TestRobust(Base):
    def test_garbage_stdin(self):
        self.assertEqual(self.run_hook("not json")[0], 0)

    def test_missing_transcript(self):
        rc, _ = self.run_hook()
        self.assertEqual(rc, 0)

    def test_parse_awaiting_skips_indented_detail_notes(self):
        txt = (
            "正文\n\n重点:\n- 已修完\n\nAWAITING:\n"
            "1. 你拍 选方案：A/B/C（建议 A）\n"
            "  - A：只改配置，最稳\n"
            "  - B：重构模块，耗时半天\n"
            "2. 你拍 同步旧机：同步（建议）/先不\n"
            "  不同步旧机今天还会报错\n"
            "3. 你做：确认账号\n"
        )
        self.assertEqual(
            bs.parse_awaiting(txt),
            [
                "你拍 选方案：A/B/C（建议 A）",
                "你拍 同步旧机：同步（建议）/先不",
                "你做：确认账号",
            ],
        )


if __name__ == "__main__":
    unittest.main()
