"""全局规则程序检查：禁切分支（PreToolUse）与补 AWAITING / 回复超标留痕（Stop）。
按 hook 的真实调用方式起子进程、stdin 喂 JSON。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tower_app.features.sessions.rule_guards import branch_guard, stop_guard

REPO = Path(__file__).resolve().parents[1]
GUARDS = REPO / "tower_app/features/sessions/rule_guards"
PYTHON = shutil.which("python3") or "python3"


def run_hook(script, payload, env):
    r = subprocess.run([PYTHON, str(GUARDS / script)], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 0, r.stderr[-500:]
    return r.stdout.strip()


class TestBranchGuard(unittest.TestCase):
    def test_blocks_switching(self):
        for cmd in ("git checkout main", "git checkout -b feat", "git switch dev",
                    "git -C /x/repo checkout main", "cd repo && git checkout main",
                    "git status; git switch -c x", "/usr/bin/git checkout HEAD~1",
                    'bash -c "git checkout main"', 'bash -lc "cd x && git switch y"',
                    "FOO=1 git checkout main", "sudo git switch x", "git checkout --orphan x",
                    "timeout 10 git checkout main", "(git checkout main)", "( cd x && git switch y )"):
            self.assertTrue(branch_guard.blocked(cmd), cmd)

    def test_allows_other_git(self):
        for cmd in ("git checkout -- a.py", "git checkout main -- a.py", "git status",
                    "git log --oneline | grep checkout", 'echo "git checkout main"',
                    "git worktree add -b x ../x", "git branch -D x", "",
                    "echo git checkout main", "rg git checkout", 'grep -r "git switch" .',
                    'bash -c "echo git switch"'):
            self.assertFalse(branch_guard.blocked(cmd), cmd)

    def test_hook_denies_via_json(self):
        out = run_hook("branch_guard.py", {"tool_name": "Bash", "tool_input": {"command": "git switch main"}}, dict(os.environ))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_hook_silent_on_allowed_or_bad_input(self):
        self.assertEqual(run_hook("branch_guard.py", {"tool_name": "Bash", "tool_input": {"command": "ls"}}, dict(os.environ)), "")
        self.assertEqual(run_hook("branch_guard.py", {"tool_name": "Read", "tool_input": {}}, dict(os.environ)), "")
        r = subprocess.run([PYTHON, str(GUARDS / "branch_guard.py")], input="not json", capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class TestStopLint(unittest.TestCase):
    def test_short_reply_clean(self):
        self.assertEqual(stop_guard.lint("**已完成。**\n- 已做：修好\n\nAWAITING: 无"), [])

    def test_flags_length_bullets_and_code_names(self):
        body = "\n".join(f"- 第{i}条说明文字" for i in range(7)) + "\n改了 board_status.py:23 的 parse_awaiting()\n" + "字" * 150
        issues = " ".join(stop_guard.lint(body + "\nAWAITING: 无"))
        for key in ("chars=", "bullets=7", "file=board_status.py", "lineref=.py:23", "func=parse_awaiting()"):
            self.assertIn(key, issues)

    def test_absolute_doc_path_and_code_block_ignored(self):
        text = "**好了。** 报告 /Users/a/Projects/T/.local/handoff/x.md\n```\nfoo.py bar()\n```\nAWAITING: 无"
        self.assertEqual(stop_guard.lint(text), [])

    def test_awaiting_after_ignored(self):
        self.assertEqual(stop_guard.lint("**好了。**\nAWAITING:\n1. 看 a.py 的 b()"), [])


class TestStopDecide(unittest.TestCase):
    def test_blocks_missing_awaiting_once(self):
        self.assertEqual(stop_guard.decide({}, "做完了")["decision"], "block")
        self.assertIsNone(stop_guard.decide({"stop_hook_active": True}, "做完了"))

    def test_awaiting_only_in_code_block_still_blocks(self):
        self.assertEqual(stop_guard.decide({}, "示例：\n```\nAWAITING: 无\n```\n做完了")["decision"], "block")

    def test_passes_with_awaiting_or_empty(self):
        self.assertIsNone(stop_guard.decide({}, "好了\n⏺ AWAITING: 无"))
        self.assertIsNone(stop_guard.decide({}, "   "))


class TestStopHook(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        self.log = self.dir / "lint.log"
        self.env = dict(os.environ, HERDR_PANE_ID="w1-1", TOWER_REPLY_LINT_LOG=str(self.log))

    def transcript(self, *rows, entry="cli"):
        path = self.dir / "t.jsonl"
        rows = [dict(r, entrypoint=entry) for r in rows]
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        return str(path)

    def test_reads_transcript_and_blocks(self):
        tp = self.transcript(
            {"type": "user", "message": {"content": "帮我修"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "修好了"}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}})
        out = run_hook("stop_guard.py", {"session_id": "s1", "transcript_path": tp}, self.env)
        self.assertEqual(json.loads(out)["decision"], "block")

    def test_tool_only_turn_not_blocked(self):
        tp = self.transcript(
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "上一轮\nAWAITING: 无"}]}},
            {"type": "user", "message": {"content": "继续"}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}})
        self.assertEqual(run_hook("stop_guard.py", {"session_id": "s1", "transcript_path": tp}, self.env), "")

    def test_last_assistant_message_preferred_and_lint_logged(self):
        text = "字" * 200 + "\nAWAITING: 无"
        tp = self.transcript({"type": "user", "message": {"content": "问"}})
        out = run_hook("stop_guard.py", {"session_id": "s2", "last_assistant_message": text, "transcript_path": tp}, self.env)
        self.assertEqual(out, "")
        line = self.log.read_text(encoding="utf-8")
        self.assertIn("s2\tchars=200", line)
        self.assertNotIn("字字", line)

    def test_script_call_not_blocked(self):
        tp = self.transcript({"type": "assistant", "message": {"content": [{"type": "text", "text": "结果 JSON"}]}}, entry="sdk-cli")
        self.assertEqual(run_hook("stop_guard.py", {"session_id": "s4", "transcript_path": tp}, self.env), "")

    def test_outside_herdr_does_nothing(self):
        env = {k: v for k, v in self.env.items() if k != "HERDR_PANE_ID"}
        self.assertEqual(run_hook("stop_guard.py", {"session_id": "s3", "last_assistant_message": "x" * 300}, env), "")
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
