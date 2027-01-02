"""沙箱守卫：Codex / Antigravity 钩子格式翻译（走真 hook.py 子进程）。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "tower_plugins/share/guard/hook.py"
INSTALLED = HOOK.parents[3] / "tower_app/features/web/share/guard/hook.py"  # 各家配置里装的是这个入口
SID = "0b1c2d3e-aaaa-bbbb-cccc-111122223333"
PRE = "[外部访客·沙箱 0a1b2c3d4e5f] "


class AdaptTest(unittest.TestCase):
    def setUp(self):
        t = Path(tempfile.mkdtemp())
        self.proj = t / "proj"
        self.proj.mkdir()
        self.env = {**os.environ, "HERDR_PANE_ID": "", "TOWER_SHARE_GUARD_DIR": str(t / "guard"), "TOWER_SHARE_WORK": str(t / "work"),
                    "TOWER_SRT_CLI": str(t / "no-srt.js")}

    def hook(self, agent, event, d, entry=HOOK):
        r = subprocess.run([sys.executable, str(entry), event, "--agent", agent], input=json.dumps(d),
                           capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def codex(self, event, **kw):
        return self.hook("codex", event, {"session_id": SID, "cwd": str(self.proj), **kw})

    def agy(self, event, **kw):
        return self.hook("agy", event, {"conversationId": SID, "cwd": str(self.proj), **kw})

    def test_hub_hears_about_direct_answers(self):
        """用户直接答了下属：三家都当幕后上下文带上，只带一次；访客那条消息不带，也不弄丢。"""
        home = self.proj.parent
        self.env["TOWER_HUB_ANSWER_LOG"] = str(home / "a.log")
        asks = {"claude": lambda text: {"session_id": SID, "cwd": str(self.proj), "prompt": text}}
        asks["codex"] = asks["claude"]
        asks["agy"] = lambda text: {"conversationId": SID, "cwd": str(self.proj), "lastUserInput": text, "invocationNum": 0}
        for agent, event in asks.items():
            say = lambda text: self.hook(agent, "prompt", event(text), INSTALLED)  # noqa: B023
            with self.subTest(agent=agent):
                (home / "hub-answer").mkdir(exist_ok=True)
                (home / "hub-answer" / SID).write_text(f"{int(time.time())}\t#3 甲线：第1条：做\n", encoding="utf-8")
                self.assertNotIn("甲线", json.dumps(say(PRE + "x"), ensure_ascii=False))
                self.assertNotIn("甲线", json.dumps(say("[外部访客] 你好 " + agent), ensure_ascii=False))
                say("主人回来了 " + agent)  # 这一条带的是「权限恢复」
                self.assertIn("甲线", json.dumps(say("接着干 " + agent), ensure_ascii=False))
                self.assertIsNone(say("再来一句 " + agent))

    def test_codex_patch_paths_checked(self):
        self.codex("prompt", prompt=PRE + "x")
        inside = "*** Begin Patch\n*** Update File: a.txt\n@@\n-x\n+y\n*** End Patch"
        self.assertIsNone(self.codex("tool", tool_name="apply_patch", tool_input={"command": inside}))
        for bad in ("*** Add File: /etc/evil\n", "*** Update File: a.txt\n*** Move to: ../../x\n", "*** Add File: sub/CLAUDE.md\n", "garbage"):
            out = self.codex("tool", tool_name="apply_patch", tool_input={"command": bad})
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", bad)
        self.assertEqual(self.codex("tool", tool_name="mcp__fs__read", tool_input={})["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_codex_bash_denied_until_rewrite_verified_and_bad_input(self):
        self.codex("prompt", prompt=PRE + "x")
        out = self.codex("tool", tool_name="Bash", tool_input={"command": "ls"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        for tool, tin in (("view_image", {"path": "/Users/x/Desktop/a.png"}), ("Bash", "not-a-dict"), ("apply_patch", ["x"])):
            out = self.codex("tool", tool_name=tool, tool_input=tin)
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", tool)

    def test_agy_broken_state_dir_denies(self):
        self.agy("prompt", lastUserInput=PRE + "x", invocationNum=0)
        (Path(self.env["TOWER_SHARE_GUARD_DIR"]) / "agy-last").chmod(0o500)
        try:
            out = self.agy("prompt", lastUserInput=PRE + "再来", invocationNum=0)
            self.assertIn(out.get("terminationBehavior"), ("terminate", None))
            self.assertEqual(self.agy("tool", toolCall={"name": "write_file", "args": {"TargetFile": "/Users/x/.zshrc"}})["decision"], "deny")
        finally:
            (Path(self.env["TOWER_SHARE_GUARD_DIR"]) / "agy-last").chmod(0o700)

    def test_missing_conversation_id_not_crash(self):
        self.assertIsNone(self.hook("agy", "tool", {"toolCall": {"name": "read_file", "args": {"Path": "/etc/hosts"}}}))

    def test_agy_owner_mid_turn_waits(self):
        self.agy("prompt", lastUserInput=PRE + "x", invocationNum=0)
        self.agy("prompt", lastUserInput="主人插话", invocationNum=3)
        self.assertEqual(self.agy("tool", toolCall={"name": "read_file", "args": {"Path": "/etc/hosts"}})["decision"], "deny")
        self.hook("agy", "stop", {"conversationId": SID})
        self.assertIsNone(self.agy("tool", toolCall={"name": "read_file", "args": {"Path": "/etc/hosts"}}))

    def test_codex_owner_untouched(self):
        self.assertIsNone(self.codex("tool", tool_name="Bash", tool_input={"command": "cat ~/.ssh/id_rsa"}))

    def test_agy_prompt_once_and_tools(self):
        out = self.agy("prompt", lastUserInput=PRE + "hi", invocationNum=0)
        self.assertIn("systemMessage", json.dumps(out))
        self.assertIsNone(self.agy("prompt", lastUserInput=PRE + "hi", invocationNum=1))  # 同一条消息不重复注入
        deny = self.agy("tool", toolCall={"name": "read_file", "args": {"Path": "/etc/hosts"}})
        self.assertEqual(deny["decision"], "deny")
        self.assertEqual(self.agy("tool", toolCall={"name": "search_web", "args": {"query": "x"}})["decision"], "deny")
        self.assertIsNone(self.agy("tool", toolCall={"name": "read_file", "args": {"Path": str(self.proj / "a.txt")}}))
        # 沙箱运行器缺失时命令一律拒绝（不裸跑）
        self.assertEqual(self.agy("tool", toolCall={"name": "run_command", "args": {"CommandLine": "ls"}})["decision"], "deny")
        self.assertIsNone(self.hook("agy", "stop", {"conversationId": SID}))
        rem = self.agy("prompt", lastUserInput="主人：继续", invocationNum=0)
        self.assertIn("主人已重新发话", json.dumps(rem, ensure_ascii=False))
        self.assertIsNone(self.agy("tool", toolCall={"name": "read_file", "args": {"Path": "/etc/hosts"}}))


if __name__ == "__main__":
    unittest.main()
