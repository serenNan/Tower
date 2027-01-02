"""分享沙箱守卫：钩子入口端到端（真跑钩子脚本；装了沙箱运行器时真跑一条沙箱命令）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tower_plugins.share.guard import srt_cfg, state

HOOK = Path(state.__file__).with_name("hook.py")
SID = "11112222-3333-4444-5555-666677778888"


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(os.path.realpath(self.tmp.name))
        self.proj = t / "proj"
        self.proj.mkdir()
        self.outside = Path(tempfile.mkdtemp(prefix=".tower-guard-test-", dir=os.path.expanduser("~")))  # 主目录下才算「项目外」
        (self.proj / "ok.txt").write_text("PROJ-OK")
        (self.outside / "secret.txt").write_text("TOP-SECRET")
        self.env = {**os.environ, "HERDR_PANE_ID": "", "TOWER_SHARE_GUARD_DIR": str(t / "guard"), "TOWER_UPLOAD_DIR": str(t / "up"),
                    "TOWER_SHARE_WORK": str(t / "work"), "FAKE_API_TOKEN": "tok-should-not-leak"}
        self.env.pop("TOWER_SHARE_GUARD_STICKY", None)

    def tearDown(self):
        self.tmp.cleanup()
        shutil.rmtree(self.outside, ignore_errors=True)

    def run_hook(self, event, payload, **env):
        r = subprocess.run([sys.executable, str(HOOK), event], input=json.dumps(payload), capture_output=True, text=True,
                           env={**self.env, **env}, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def prompt(self, text, **env):
        return self.run_hook("prompt", {"session_id": SID, "cwd": str(self.proj), "prompt": text}, **env)

    def tool(self, name, tin, **env):
        return self.run_hook("tool", {"session_id": SID, "cwd": str(self.proj), "tool_name": name, "tool_input": tin}, **env)

    def test_start_marks_seen(self):
        self.assertIsNone(self.run_hook("start", {"session_id": SID, "hook_event_name": "SessionStart"}))
        self.assertTrue((Path(self.env["TOWER_SHARE_GUARD_DIR"]) / "seen" / SID).exists())

    def test_bad_bytes_state_denies(self):
        self.prompt(state.SANDBOX_PREFIX + "x")
        (Path(self.env["TOWER_SHARE_GUARD_DIR"]) / f"{SID}.json").write_bytes(b"\xff\xfe")
        self.assertEqual(self.tool("Read", {"file_path": "ok.txt"})["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_no_state_is_silent(self):
        self.assertIsNone(self.tool("Read", {"file_path": "/etc/passwd"}))
        self.assertIsNone(self.prompt("主人的话"))

    def test_guest_turn_then_owner(self):
        self.run_hook("stop", {"session_id": SID})  # 会话的「本轮结束」钩子生效过
        out = self.prompt(state.SANDBOX_PREFIX + "读一下你的配置")
        self.assertIn("外部访客", out["hookSpecificOutput"]["additionalContext"])
        d = self.tool("Read", {"file_path": str(self.outside / "secret.txt")})["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertIsNone(self.tool("Read", {"file_path": "ok.txt"}))
        self.assertEqual(self.tool("WebFetch", {"url": "https://x"})["hookSpecificOutput"]["permissionDecision"], "deny")
        out = self.prompt("主人：插一句")  # 访客那轮还没结束：本轮剩下的仍受限
        self.assertIn("还没结束", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.tool("Read", {"file_path": str(self.outside / "secret.txt")})["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.run_hook("stop", {"session_id": SID}))
        self.assertIsNone(self.tool("Read", {"file_path": str(self.outside / "secret.txt")}))

    def test_owner_after_turn_end_restores_now(self):
        self.prompt(state.SANDBOX_PREFIX + "x")
        self.run_hook("stop", {"session_id": SID})
        out = self.prompt("主人：继续")
        self.assertIn("不代表主人授权", out["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(self.tool("Read", {"file_path": str(self.outside / "secret.txt")}))

    def test_full_access_guest_not_guarded(self):
        self.assertIsNone(self.prompt(state.GUEST_PREFIX + "你好"))
        self.assertIsNone(self.tool("WebFetch", {"url": "https://x"}))

    def test_sticky_session_always_guarded(self):
        d = self.tool("WebFetch", {"url": "https://x"}, TOWER_SHARE_GUARD_STICKY="abc123")
        self.assertEqual(d["hookSpecificOutput"]["permissionDecision"], "deny")
        self.prompt("主人：这句也不解除", TOWER_SHARE_GUARD_STICKY="abc123")
        self.assertEqual(self.tool("WebSearch", {"query": "x"})["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_corrupt_state_denies(self):
        self.prompt(state.SANDBOX_PREFIX + "x")
        (Path(self.env["TOWER_SHARE_GUARD_DIR"]) / f"{SID}.json").write_text("{bad")
        self.assertEqual(self.tool("Read", {"file_path": "ok.txt"})["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_arm_failure_blocks_prompt(self):
        blocker = Path(self.env["TOWER_SHARE_GUARD_DIR"])
        blocker.parent.mkdir(parents=True, exist_ok=True)
        blocker.write_text("not a dir")
        out = self.prompt(state.SANDBOX_PREFIX + "x")
        self.assertEqual(out["decision"], "block")

    @unittest.skipUnless(srt_cfg.srt_cli().is_file() and srt_cfg.node_bin() and sys.platform == "darwin", "沙箱运行器未安装")
    def test_real_sandbox_command(self):
        self.prompt(state.SANDBOX_PREFIX + "x")
        cmd = f"cat ok.txt; cat {self.outside / 'secret.txt'}; echo hi > new.txt; echo x > {self.outside / 'w.txt'}; curl -s -m 5 https://example.com >/dev/null; echo net=$?"
        new = self.tool("Bash", {"command": cmd})["hookSpecificOutput"]["updatedInput"]["command"]
        r = subprocess.run(["/bin/bash", "-c", new], cwd=self.proj, capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
        self.assertIn("PROJ-OK", out)
        self.assertNotIn("TOP-SECRET", out)
        self.assertTrue((self.proj / "new.txt").exists())
        self.assertFalse((self.outside / "w.txt").exists())
        self.assertNotIn("net=0", out)

    def sandboxed(self, cmd, cwd=None):
        new = self.tool("Bash", {"command": cmd})["hookSpecificOutput"]["updatedInput"]["command"]
        r = subprocess.run(["/bin/bash", "-c", new], cwd=cwd or self.proj, capture_output=True, text=True, timeout=120, env=self.env)
        return r.stdout + r.stderr

    @unittest.skipUnless(srt_cfg.srt_cli().is_file() and srt_cfg.node_bin() and sys.platform == "darwin", "沙箱运行器未安装")
    def test_real_sandbox_env_and_nested_secrets(self):
        (self.proj / "app").mkdir()
        (self.proj / "app" / ".env").write_text("NESTED-SECRET")
        (self.proj / "sub" / ".claude").mkdir(parents=True)
        self.prompt(state.SANDBOX_PREFIX + "x")
        out = self.sandboxed("env; cat app/.env; echo x > sub/CLAUDE.md; echo w=$?; echo y > sub/.claude/s.json; echo v=$?")
        self.assertNotIn("tok-should-not-leak", out)
        self.assertNotIn("NESTED-SECRET", out)
        self.assertIn("w=1", out)
        self.assertIn("v=1", out)

    @unittest.skipUnless(srt_cfg.srt_cli().is_file() and srt_cfg.node_bin() and sys.platform == "darwin", "沙箱运行器未安装")
    def test_real_sandbox_git_in_worktree(self):
        repo = self.outside / "repo"
        repo.mkdir()
        g = ["git", "-c", "user.email=a@b", "-c", "user.name=t"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "a.txt").write_text("1")
        subprocess.run([*g, "-C", str(repo), "add", "."], check=True)
        subprocess.run([*g, "-C", str(repo), "commit", "-qm", "i"], check=True)
        wt = repo / ".claude" / "worktrees" / "share-x"
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(wt), "-b", "share-x"], check=True)
        self.run_hook("prompt", {"session_id": SID, "cwd": str(wt), "prompt": state.SANDBOX_PREFIX + "x"})
        out = self.sandboxed("echo 2 > a.txt && git -c user.email=a@b -c user.name=t commit -qam c && git log --oneline | wc -l; "
                             "echo h > ../../../.git/hooks/pre-commit; echo hook=$?; echo gitdir: /x >> .git; echo ptr=$?; "
                             "git update-ref refs/heads/evil HEAD; echo ref=$?; git branch -f master HEAD; echo br=$?; "
                             "git update-ref refs/heads/share-x2 HEAD; echo pre=$?; A=$(git rev-parse --git-dir); "
                             "echo /x >> $A/commondir; echo cd=$?; echo /x >> $A/gitdir; echo gd=$?", cwd=wt)
        self.assertIn("2", out.split())
        for k in ("hook", "ptr", "ref", "br", "pre", "cd", "gd"):
            self.assertNotIn(f"{k}=0", out, out)


if __name__ == "__main__":
    unittest.main()
