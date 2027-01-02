"""hub_ctx_guard.py 的单测：mock 掉所有 herdr 子进程调用，transcript 用临时文件伪造，
TOWER_TASKS_FILE / CTX_GUARD_STATE / CLAUDE_PROJECTS_DIR 三个环境变量隔离，不碰真实台账/真实
~/.claude/projects。触发判据现在靠 pane 尾部文本(WAIT_MARKERS)，不是 herdr agent_status。"""
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/hub/board/hub_ctx_guard.py"

_spec = importlib.util.spec_from_file_location("hub_ctx_guard", SCRIPT)
hub_ctx_guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub_ctx_guard)

REPO_DIR = "/fake/repo"
SESSION = "sess-1"
WAITING_TEXT = "⏺ 派了两个 subagent 去查\n✻ Waiting for 2 background agents to finish\n"
IDLE_TEXT = "⏺ REPORT done\n  new task? /clear to save 12.3k tokens\n❯ \n"


def write_transcript(base, repo, session, model, used_tokens):
    d = Path(base) / re.sub(r"[^A-Za-z0-9]", "-", repo)
    d.mkdir(parents=True, exist_ok=True)
    row = {"type": "assistant", "isSidechain": False,
           "message": {"model": model, "usage": {"input_tokens": used_tokens,
                       "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}
    (d / f"{session}.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")


def task(id, session=SESSION, pane="w1:p1", agent="herdr-test-agent", repo=REPO_DIR, title="任务",
         state="running", guard=None):
    """默认 agent 是调度台派出的 herdr label(非空)——只有明确测试「非派出会话」的用例才传空串。
    guard 默认 None 即不写进字典(缺字段)；传 True/False 才会带上 guard 键。"""
    d = {"id": id, "state": state, "session": session, "pane": pane, "agent": agent,
         "repo": repo, "title": title}
    if guard is not None:
        d["guard"] = guard
    return d


class Base(unittest.TestCase):
    """每条测试各自一套隔离环境：临时 tasks.json / ctx-guard 状态文件 / projects 目录 / tg-board.log。
    TG_BOARD_LOG 在这里统一设，任何一条测试都不许漏——否则 hub_ctx_guard.py 会往真实
    <repo>/.local/tg-board.log 里写假记录(2026-09-08 出过这个事故)。"""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        self.tasks_path = base / "tasks.json"
        self.state_path = base / "ctx-guard.json"
        self.log_path = base / "tg-board.log"
        self.projects_dir = base / "projects"
        self.projects_dir.mkdir()
        env = {"TOWER_TASKS_FILE": str(self.tasks_path), "CTX_GUARD_STATE": str(self.state_path),
               "CLAUDE_PROJECTS_DIR": str(self.projects_dir), "TG_BOARD_LOG": str(self.log_path)}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                  for k, v in old.items()])

    def write_tasks(self, tasks):
        self.tasks_path.write_text(json.dumps({"next_id": 99, "tasks": tasks}), encoding="utf-8")

    def write_state(self, state):
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def load_state(self):
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def transcript(self, model, used_tokens, repo=REPO_DIR, session=SESSION):
        write_transcript(self.projects_dir, repo, session, model, used_tokens)

    def run_main(self, argv=None, herdr_text=""):
        """跑 main()，mock 掉所有 herdr 子进程；herdr_text 是 `agent read` 该返回的 pane 文本。
        返回 (stdout, mock_run)，供断言 herdr 有没有被调、调用参数是什么。"""
        def fake_run(cmd, **kw):
            if cmd[:3] == ["herdr", "agent", "read"]:
                return subprocess.CompletedProcess(cmd, 0, herdr_text, "")
            if cmd[:3] == ["herdr", "agent", "prompt"]:
                return subprocess.CompletedProcess(cmd, 0, "", "")
            raise AssertionError(f"unexpected herdr call: {cmd}")
        with mock.patch.object(hub_ctx_guard.subprocess, "run", side_effect=fake_run) as m:
            buf = io.StringIO()
            with redirect_stdout(buf):
                hub_ctx_guard.main(argv or [])
            return buf.getvalue(), m


class TestHardBandNoWaitingTriggers(Base):
    """38%(≥HARD) + pane 文本无等待字样(视为真空闲) → 压，且状态文件记时间戳。"""

    def test_triggers_and_records(self):
        self.transcript("claude-opus-5", 380_000)  # 1M 窗口 → 38%
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        prompt_calls = [c for c in m.call_args_list if c.args[0][:3] == ["herdr", "agent", "prompt"]]
        self.assertEqual(len(prompt_calls), 1)
        self.assertIn("/compact", prompt_calls[0].args[0])
        self.assertIn("→ /compact", out)
        self.assertIn(SESSION, self.load_state())


class TestBelowSoftSkips(Base):
    """20%(<SOFT) → 不触发，即使 pane 文本在等 subagent。"""

    def test_skips(self):
        self.transcript("claude-opus-5", 200_000)  # 20%
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertFalse(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))
        self.assertEqual(self.load_state(), {})


class TestSoftBandWaitingTriggers(Base):
    """32%(SOFT~HARD 之间) + 等 subagent 字样 → 压(首选档)。"""

    def test_triggers(self):
        self.transcript("claude-opus-5", 320_000)  # 32%
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertTrue(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))
        self.assertIn("→ /compact", out)


class TestSoftBandNoWaitingSkips(Base):
    """32% + 无等待字样 → 不触发(够不到 HARD，也不是等 subagent 的首选档)。"""

    def test_skips(self):
        self.transcript("claude-opus-5", 320_000)
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        self.assertFalse(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))


class TestBelowSoftEvenWaitingSkips(Base):
    """28%(<SOFT) + 等 subagent 字样 → 仍不触发。"""

    def test_skips(self):
        self.transcript("claude-opus-5", 280_000)
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertFalse(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))


class TestCooldown(Base):
    """冷却对两档都生效：32%+等待中，5 分钟前压过 → 不触发；25 分钟前压过 → 触发。
    38%+真空闲，5 分钟前压过 → 也不触发(冷却不区分档位)。"""

    def test_soft_band_within_cooldown_skips(self):
        self.transcript("claude-opus-5", 320_000)
        self.write_tasks([task(1)])
        self.write_state({SESSION: (datetime.now() - timedelta(minutes=5)).isoformat()})
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertFalse(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))

    def test_soft_band_past_cooldown_triggers(self):
        self.transcript("claude-opus-5", 320_000)
        self.write_tasks([task(1)])
        self.write_state({SESSION: (datetime.now() - timedelta(minutes=25)).isoformat()})
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertTrue(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))

    def test_hard_band_within_cooldown_also_skips(self):
        self.transcript("claude-opus-5", 380_000)
        self.write_tasks([task(1)])
        self.write_state({SESSION: (datetime.now() - timedelta(minutes=5)).isoformat()})
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        self.assertFalse(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))


class TestMissingTranscriptSkipsWithoutCrashing(Base):
    """一条任务 transcript 不存在 → 跳过；guard 不崩，另一条正常任务照常处理并触发。"""

    def test_one_missing_other_processed(self):
        self.transcript("claude-opus-5", 380_000, session="sess-good")
        self.write_tasks([task(1, session="sess-missing"), task(2, session="sess-good")])
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        self.assertIn("#1 跳过(无 usage)", out)
        self.assertIn("#2", out)
        self.assertIn("→ /compact", out)


class TestDryRunNoHerdrCalls(Base):
    """--dry-run: herdr 一次都不被调用(read 也不调，只按 HARD 档假设无等待预览)，状态文件不写。"""

    def test_no_calls_and_state_untouched(self):
        self.transcript("claude-opus-5", 380_000)
        self.write_tasks([task(1)])
        out, m = self.run_main(argv=["--dry-run"], herdr_text=IDLE_TEXT)
        self.assertEqual(m.call_count, 0)
        self.assertFalse(self.state_path.exists())
        self.assertIn("dry-run", out)


class TestSonnetWindowDiffersFromOpus(Base):
    """同样 90000 token：opus/默认 1M 窗口只占 9%(<SOFT，跳过)；sonnet 200k 窗口占 45%(≥HARD，触发)。"""

    def test_opus_window_skips(self):
        self.transcript("claude-opus-5", 90_000)
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        self.assertFalse(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))

    def test_sonnet_window_triggers(self):
        self.transcript("claude-sonnet-4-5-20250929", 90_000)
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        self.assertTrue(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))


class TestAgentEmptyStringSkips(Base):
    """agent 为空串（用户自己手开的 pane，没有调度台登记的 herdr label）→ 一律跳过，哪怕占比
    45%、pane 正在等 subagent 本来必触发也不行；不发起任何 herdr 调用，汇总里要有跳过原因。"""

    def test_skips_without_any_herdr_call(self):
        self.transcript("claude-opus-5", 450_000)  # 45%
        self.write_tasks([task(1, agent="")])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertEqual(m.call_count, 0)
        self.assertIn("#1 45% 跳过(非派出会话)", out)


class TestAgentKeyMissingSkips(Base):
    """agent 字段整个不存在(不是空串)——比如老数据/其它来源写入的任务——同样按未派出处理，跳过。"""

    def test_skips_when_key_absent(self):
        self.transcript("claude-opus-5", 450_000)
        t = task(1)
        del t["agent"]
        self.write_tasks([t])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertEqual(m.call_count, 0)
        self.assertIn("#1 45% 跳过(非派出会话)", out)


class TestGuardFalseSkips(Base):
    """guard: false 是手动豁免开关——agent 非空、45%、等待中本来必触发，但 guard=false 时不触发。"""

    def test_skips(self):
        self.transcript("claude-opus-5", 450_000)
        self.write_tasks([task(1, guard=False)])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertEqual(m.call_count, 0)
        self.assertIn("#1 45% 跳过(guard=false)", out)


class TestGuardFieldMissingStillTriggers(Base):
    """guard 字段不存在时视为允许(不是当成 false)——同样 45%+等待中的任务照常触发。"""

    def test_triggers(self):
        self.transcript("claude-opus-5", 450_000)
        self.write_tasks([task(1)])  # 不传 guard，字典里没有这个键
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertTrue(any(c.args[0][:3] == ["herdr", "agent", "prompt"] for c in m.call_args_list))
        self.assertIn("→ /compact", out)


class TestAddressingPrefersAgentField(Base):
    """有 agent(label) 字段时优先用它寻址，而不是 pane。"""

    def test_prompt_uses_agent_name(self):
        self.transcript("claude-opus-5", 380_000)
        self.write_tasks([task(1, pane="w1:p1", agent="herdr-my-label")])
        out, m = self.run_main(herdr_text=IDLE_TEXT)
        prompt_calls = [c for c in m.call_args_list if c.args[0][:3] == ["herdr", "agent", "prompt"]]
        self.assertEqual(prompt_calls[0].args[0][3], "herdr-my-label")


class TestNeverWritesRealTgBoardLog(Base):
    """回归测试(2026-09-08 事故：假数据写进了真实 <repo>/.local/tg-board.log)。跑一次真会走到
    写日志这条路径的完整流程，断言真实台账日志文件原封不动——写日志前必须读 TG_BOARD_LOG
    环境变量，不能在 import 时把路径钉死成模块常量。"""

    REAL_LOG = REPO / ".local" / "tg-board.log"

    def test_real_log_file_untouched(self):
        existed = self.REAL_LOG.exists()
        before = (self.REAL_LOG.stat().st_mtime, self.REAL_LOG.stat().st_size) if existed else None
        self.transcript("claude-opus-5", 450_000)
        self.write_tasks([task(1)])
        out, m = self.run_main(herdr_text=WAITING_TEXT)
        self.assertIn("→ /compact", out)  # 确认真的走到了写日志这条路径，不是空跑
        self.assertTrue(self.log_path.exists())  # 假路径(临时目录)确实被写了
        self.assertEqual(self.REAL_LOG.exists(), existed)  # 真实文件有没有被"从无到有"创建
        if existed:
            self.assertEqual((self.REAL_LOG.stat().st_mtime, self.REAL_LOG.stat().st_size), before)


class TestDefaultWindowSource(unittest.TestCase):
    """窗口常量在 guard 里自带一份（guard 不 import tower_app），必须与 tower_app/ctx.py 同值。"""

    def test_default_window_与_ctx_一致(self):
        import sys
        sys.path.insert(0, str(REPO))
        from tower_app import ctx
        self.assertEqual(hub_ctx_guard.DEFAULT_WINDOW, ctx.DEFAULT_WINDOW)

    def test_不import_ctx(self):
        self.assertNotIn("import ctx", SCRIPT.read_text(encoding="utf-8"))
        self.assertFalse(hasattr(hub_ctx_guard, "ctx"))


if __name__ == "__main__":
    unittest.main()
