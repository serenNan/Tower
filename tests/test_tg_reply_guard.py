"""tg_reply_guard.py 的单测：mock 掉所有 subprocess.run（tasks.py get / ctx.py），
stdin 用 io.StringIO 伪造 hook JSON，不碰真实台账、不真跑 ctx.py。Bark 单独 mock
tg_bark.notify（不靠 tests/__init__.py 的 BARK_KEY 屏蔽兜底，要断言调用参数）。"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "skills/central-hub/scripts"
SCRIPT = REPO / "tower_plugins/telegram/tg_reply_guard.py"

sys.path.insert(0, str(SCRIPTS_DIR))

_spec = importlib.util.spec_from_file_location("tg_reply_guard", SCRIPT)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

sys.path.insert(0, str(SCRIPTS_DIR))
import tg_bark  # noqa: E402  与 guard._notify_bark 里懒加载的 `import tg_bark` 共用同一模块对象


def fake_run_factory(task=None, task_rc=0, ctx_line="🤖 Opus 5  🧠 medium  📁 Tower  ⚡ 17%  📅 40%",
                      ctx_rc=0, task_list=None, calls=None):
    """伪造 subprocess.run：区分 tasks.py get / tasks.py list / ctx.py 三类调用。
    calls（可选 list）记录每次 ctx.py 调用的 cmd，供断言用了哪个 transcript。"""
    def fake_run(cmd, **kw):
        if "tower_app.tasks" in cmd:
            if "list" in cmd:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(task_list or []), "")
            out = json.dumps(task) if task is not None else ""
            return subprocess.CompletedProcess(cmd, task_rc, out, "")
        if any("ctx.py" in c for c in cmd):
            if calls is not None:
                calls.append(cmd)
            return subprocess.CompletedProcess(cmd, ctx_rc, (ctx_line + "\n") if ctx_line else "", "")
        raise AssertionError(f"unexpected subprocess call: {cmd}")
    return fake_run


GROUP = "-100555000111"  # 假话题群号；run_guard 默认把它配成 TOWER_TG_CHAT


def run_guard(tool_input, transcript_path="/fake/t.jsonl", channel_is_tg=True, group=GROUP, **fake_kw):
    """channel_is_tg 默认 True：现有测试都在模拟「已确认是 TG 入站」的场景，直接 mock
    掉渠道判据本身，不用给每条测试造带 TG 标记的真 transcript 文件。渠道判据的解析
    逻辑本身在 test_tg_turn.py 单独测；这里只测「判定结果如何影响 guard 的放行/拦截」。
    channel_is_tg=None：不 mock，走真实 _channel_is_tg/tg_turn 实现——端到端回归测试用。"""
    payload = json.dumps({"tool_input": tool_input, "transcript_path": transcript_path})
    buf = io.StringIO()
    patches = [mock.patch.object(guard.subprocess, "run", side_effect=fake_run_factory(**fake_kw)),
               mock.patch.object(guard.sys, "stdin", io.StringIO(payload))]
    if channel_is_tg is not None:
        patches.append(mock.patch.object(guard, "_channel_is_tg", return_value=channel_is_tg))
    with ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        stack.enter_context(mock.patch.dict(os.environ, {"TOWER_TG_CHAT": group or ""}))
        stack.enter_context(redirect_stdout(buf))
        guard.main()
    out = buf.getvalue().strip()
    return json.loads(out) if out else None


class TestChannelGate(unittest.TestCase):
    """2026-09-14 用户定：入站不是 TG 就不许往 TG 发，纯脚本硬拦，不靠模型自觉。"""

    def test_non_tg_turn_denies_before_any_other_check(self):
        r = run_guard({"chat_id": "1", "text": "没编号一句话"}, channel_is_tg=False)
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("终端", r["hookSpecificOutput"]["permissionDecisionReason"])

    def test_non_tg_turn_deny_reason_is_short(self):
        r = run_guard({"chat_id": "1", "text": "没编号一句话"}, channel_is_tg=False)
        self.assertLessEqual(len(r["hookSpecificOutput"]["permissionDecisionReason"]), 40)

    def test_non_tg_turn_denies_even_with_files(self):
        # 渠道判据是第一道闸，比 files/escape/title 检查更早，别的检查不该抢先跑
        r = run_guard({"chat_id": "1", "text": "hi", "files": ["/a.png"]}, channel_is_tg=False)
        reason = r["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertNotIn("tg_send.sh", reason)

    def test_non_tg_turn_does_not_notify_bark(self):
        with mock.patch.object(tg_bark, "notify") as bark_mock:
            run_guard({"chat_id": "1", "text": "没编号一句话"}, channel_is_tg=False)
        bark_mock.assert_not_called()

    def test_tg_turn_passes_gate_unaffected(self):
        r = run_guard({"chat_id": "1", "format": "text", "text": "hi v2.1"},
                       channel_is_tg=True, ctx_line=None)
        self.assertIsNone(r)  # 走到后面 ctx 拿不到 -> 隐式 allow，跟原行为一致

    def test_general_group_real_channel_tag_no_prefix_passes_real_gate(self):
        # 2026-09-15 实测 bug 的端到端回归：走真实 _channel_is_tg（不 mock），General
        # 群消息只有插件 channel 标签、没有 [TG #N] 前缀，不该被渠道闸拦下。
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
        f.write(json.dumps({"type": "assistant",
                             "message": {"content": [{"type": "text", "text": "上一轮"}]}}) + "\n")
        f.write(json.dumps({"type": "user", "message": {"content": [{"type": "text",
                 "text": '<channel source="plugin:telegram:telegram" chat_id="-100" '
                         'message_id="1" user="1" user_id="1" ts="2026-09-15T00:00:00.000Z">'
                         '咋样了'}]}}) + "\n")
        f.close()
        self.addCleanup(lambda: Path(f.name).unlink(missing_ok=True))
        r = run_guard({"chat_id": "1", "text": "没编号一句话"}, transcript_path=f.name,
                       channel_is_tg=None, ctx_line=None)  # channel_is_tg=None -> 不 mock，走真实实现
        self.assertIsNone(r)  # 没被拦（不是 deny）


class TestFilesDeny(unittest.TestCase):
    def test_files_non_empty_denies(self):
        r = run_guard({"chat_id": "1", "text": "hi", "files": ["/a.png"]})
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("tg_send.sh", r["hookSpecificOutput"]["permissionDecisionReason"])


class TestEscapeDeny(unittest.TestCase):
    def test_unescaped_reserved_denies(self):
        r = run_guard({"chat_id": "1", "format": "markdownv2", "text": "*#1 标题*\n\n版本 v2.1 上线"})
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("escape", r["hookSpecificOutput"]["permissionDecisionReason"])

    def test_text_format_skips_escape_check(self):
        # text 格式不跑转义规则；无编号所以标题检查也放行；没有 ctx_line 就不追加 → 无输出
        r = run_guard({"chat_id": "1", "format": "text", "text": "hi v2.1"}, ctx_line=None)
        self.assertIsNone(r)


class TestTitleCheck(unittest.TestCase):
    def test_mismatched_title_denies(self):
        task = {"id": 3, "title": "台账原标题"}
        r = run_guard({"chat_id": "1", "text": "*#3 我编的标题*\n\n正文"}, task=task)
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("台账原标题", r["hookSpecificOutput"]["permissionDecisionReason"])

    def test_matching_title_passes_through_to_ctx_append(self):
        task = {"id": 3, "title": "台账原标题"}
        r = run_guard({"chat_id": "1", "text": "*#3 台账原标题*\n\n正文"}, task=task)
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "allow")
        self.assertIn("🤖", r["hookSpecificOutput"]["updatedInput"]["text"])

    def test_title_with_old_id_suffix_passes(self):
        task = {"id": 3, "title": "台账原标题"}
        r = run_guard({"chat_id": "1", "text": "*#3 台账原标题（原#7）*\n\n正文"}, task=task)
        if r is not None:
            self.assertNotEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_no_headline_number_passes(self):
        r = run_guard({"chat_id": "1", "text": "没有编号的一句话"}, task=None, ctx_line=None)
        self.assertIsNone(r)

    def test_unknown_task_id_passes(self):
        r = run_guard({"chat_id": "1", "text": "*#99 随便什么*\n\n正文"}, task=None, task_rc=1,
                       ctx_line=None)
        self.assertIsNone(r)


class TestCtxAppend(unittest.TestCase):
    def test_appends_text_format_as_is(self):
        r = run_guard({"chat_id": "1", "format": "text", "text": "没编号一句话"},
                       ctx_line="🤖 Opus 5  🧠 medium  📁 Tower  ⚡ 20%")
        text = r["hookSpecificOutput"]["updatedInput"]["text"]
        self.assertTrue(text.endswith("🤖 Opus 5  🧠 medium  📁 Tower  ⚡ 20%"))

    def test_appends_markdownv2_line_escaped(self):
        # "Fable 5.1" 带保留字 `.`，转义成 `\.`；`%` 不是 MarkdownV2 保留字，原样。
        r = run_guard({"chat_id": "1", "format": "markdownv2", "text": "没编号一句话"},
                       ctx_line="🤖 Fable 5.1  ⚡ 20%")
        text = r["hookSpecificOutput"]["updatedInput"]["text"]
        self.assertTrue(text.endswith("🤖 Fable 5\\.1  ⚡ 20%"))

    def test_already_has_new_format_line_not_duplicated(self):
        r = run_guard({"chat_id": "1", "text": "一句话\n\n🤖 Opus 5  ⚡ 5%"},
                       ctx_line="🤖 Opus 5  ⚡ 20%")
        self.assertIsNone(r)

    def test_already_has_old_format_line_not_duplicated(self):
        r = run_guard({"chat_id": "1", "text": "一句话\n\n_上下文已用 5%_"},
                       ctx_line="🤖 Opus 5  ⚡ 20%")
        self.assertIsNone(r)

    def test_ctx_fetch_failure_no_output(self):
        r = run_guard({"chat_id": "1", "text": "没编号一句话"}, ctx_line=None)
        self.assertIsNone(r)


class TestGroupUnconfigured(unittest.TestCase):
    """TOWER_TG_CHAT 未配置：群相关检查整项跳过，hook 不 deny、不崩，其余检查照旧。"""

    TASKS = [{"id": 5, "state": "running", "topic": 42, "session": "sess-abc", "repo": "/repo/x"}]

    def test_empty_chat_id_not_mistaken_for_group(self):
        r = run_guard({"chat_id": "", "text": "没编号一句话", "reply_to": 42}, group=None,
                       task_list=self.TASKS, ctx_line="🤖 Opus 5  ⚡ 33%")
        text = r["hookSpecificOutput"]["updatedInput"]["text"]
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "allow")
        self.assertIn("33%", text)  # 走调度台自己的尾注，没去按话题查任务

    def test_group_chat_id_gets_no_special_topic_handling(self):
        r = run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42}, group=None,
                       task_list=self.TASKS, ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_other_checks_still_apply(self):
        r = run_guard({"chat_id": "1", "text": "hi", "files": ["/a.png"]}, group=None)
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")


class TestTopicCtx(unittest.TestCase):
    """群里回复到某任务的话题(topic)时，尾注要拼该任务会话自己的占比，不是调度台的。"""

    def test_topic_reply_uses_task_session_ctx_and_drops_effort(self):
        task_list = [{"id": 5, "state": "running", "topic": 42, "session": "sess-abc",
                       "repo": "/repo/x"}]
        calls = []
        fake_path = "/fake/projects/proj-x/sess-abc.jsonl"
        with mock.patch.object(guard.glob, "glob", return_value=[fake_path]):
            r = run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42},
                           task_list=task_list, calls=calls,
                           ctx_line="🤖 Opus 5  🧠 medium  📁 x  ⚡ 33%")
        self.assertIsNotNone(r)
        text = r["hookSpecificOutput"]["updatedInput"]["text"]
        self.assertIn("33%", text)
        self.assertNotIn("🧠", text)  # effort 段：只能查到调用方(调度台)的，冒充会显示错，丢掉
        self.assertTrue(any("--file" in c and fake_path in c for c in calls))
        self.assertTrue(any("--cwd" in c and "/repo/x" in c for c in calls))
        self.assertTrue(all("/fake/t.jsonl" not in c for c in calls))

    def test_topic_task_without_session_no_append(self):
        task_list = [{"id": 5, "state": "running", "topic": 42, "session": ""}]
        r = run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42},
                       task_list=task_list, ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertIsNone(r)

    def test_topic_transcript_not_found_no_append(self):
        task_list = [{"id": 5, "state": "running", "topic": 42, "session": "sess-missing"}]
        with mock.patch.object(guard.glob, "glob", return_value=[]):
            r = run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42},
                           task_list=task_list, ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertIsNone(r)

    def test_reply_to_not_matching_any_topic_falls_back_to_dispatcher(self):
        task_list = [{"id": 5, "state": "running", "topic": 999, "session": "sess-abc"}]
        calls = []
        r = run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42},
                       transcript_path="/fake/t.jsonl", task_list=task_list, calls=calls,
                       ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertIsNotNone(r)
        self.assertTrue(any("/fake/t.jsonl" in c for c in calls))

    def test_closed_task_topic_ignored_falls_back_to_dispatcher(self):
        task_list = [{"id": 5, "state": "closed", "topic": 42, "session": "sess-abc"}]
        calls = []
        r = run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42},
                       transcript_path="/fake/t.jsonl", task_list=task_list, calls=calls,
                       ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertIsNotNone(r)
        self.assertTrue(any("/fake/t.jsonl" in c for c in calls))

    def test_general_topic_no_reply_to_uses_dispatcher(self):
        calls = []
        r = run_guard({"chat_id": GROUP, "text": "没编号一句话"},
                       transcript_path="/fake/t.jsonl", calls=calls, ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertIsNotNone(r)
        self.assertTrue(any("/fake/t.jsonl" in c for c in calls))

    def test_private_chat_uses_dispatcher_regardless_of_reply_to(self):
        calls = []
        r = run_guard({"chat_id": "123456", "text": "没编号一句话", "reply_to": 42},
                       transcript_path="/fake/t.jsonl", task_list=[{"id": 5, "state": "running",
                       "topic": 42, "session": "sess-abc"}], calls=calls,
                       ctx_line="🤖 Opus 5  ⚡ 33%")
        self.assertIsNotNone(r)
        self.assertTrue(any("/fake/t.jsonl" in c for c in calls))


class TestBarkOnAllow(unittest.TestCase):
    """2026-09-13 用户定：放行时每条都推 Bark；deny 不推，Bark 异常不影响放行。"""

    def test_general_chat_allow_notifies_central_dispatch_title(self):
        with mock.patch.object(tg_bark, "notify") as bark_mock:
            r = run_guard({"chat_id": "1", "text": "没编号一句话"}, ctx_line=None)
        self.assertIsNone(r)  # ctx 拿不到 -> 隐式 allow(无输出)，但 bark 仍要推
        bark_mock.assert_called_once_with("总管", "没编号一句话")

    def test_topic_reply_allow_notifies_task_title(self):
        task_list = [{"id": 5, "state": "running", "topic": 42, "session": "sess-abc"}]
        with mock.patch.object(tg_bark, "notify") as bark_mock, \
             mock.patch.object(guard.glob, "glob", return_value=[]):
            run_guard({"chat_id": GROUP, "text": "没编号一句话", "reply_to": 42},
                       task_list=task_list, ctx_line=None)
        bark_mock.assert_called_once_with("#5 ", "没编号一句话")

    def test_files_deny_does_not_notify(self):
        with mock.patch.object(tg_bark, "notify") as bark_mock:
            run_guard({"chat_id": "1", "text": "hi", "files": ["/a.png"]})
        bark_mock.assert_not_called()

    def test_title_mismatch_deny_does_not_notify(self):
        task = {"id": 3, "title": "台账原标题"}
        with mock.patch.object(tg_bark, "notify") as bark_mock:
            run_guard({"chat_id": "1", "text": "*#3 我编的标题*\n\n正文"}, task=task)
        bark_mock.assert_not_called()

    def test_bark_exception_does_not_break_allow(self):
        with mock.patch.object(tg_bark, "notify", side_effect=RuntimeError("boom")):
            r = run_guard({"chat_id": "1", "format": "text", "text": "hi v2.1"}, ctx_line=None)
        self.assertIsNone(r)


class TestFailOpen(unittest.TestCase):
    def test_bad_json_stdin_silent(self):
        buf = io.StringIO()
        with mock.patch.object(guard.sys, "stdin", io.StringIO("not json")), redirect_stdout(buf):
            guard.main()
        self.assertEqual(buf.getvalue(), "")

    def test_subprocess_exception_fail_open(self):
        payload = json.dumps({"tool_input": {"chat_id": "1", "text": "*#1 x*\n\n正文"},
                               "transcript_path": "/fake/t.jsonl"})
        buf = io.StringIO()

        def boom(cmd, **kw):
            raise OSError("boom")

        with mock.patch.object(guard.subprocess, "run", side_effect=boom), \
             mock.patch.object(guard.sys, "stdin", io.StringIO(payload)), \
             mock.patch.object(guard, "_channel_is_tg", return_value=True), redirect_stdout(buf):
            guard.main()
        # 台账查询异常按「查不到」处理(放行)，ctx 查询异常同样吞掉 → 应无 deny 输出
        out = buf.getvalue().strip()
        if out:
            self.assertNotEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
