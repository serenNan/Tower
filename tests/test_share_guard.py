"""分享沙箱守卫：访客轮判定与工具放行表。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.share.guard import policy, state

SID = "abcdef12-3456-7890-abcd-ef1234567890"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(os.path.realpath(self.tmp.name))
        self.proj, self.ups = t / "proj", t / "uploads"
        (self.proj / "src").mkdir(parents=True)
        self.ups.mkdir()
        (self.proj / "src" / "a.py").write_text("x")
        self.env = mock.patch.dict(os.environ, {"TOWER_SHARE_GUARD_DIR": str(t / "guard"), "TOWER_UPLOAD_DIR": str(self.ups),
                                                "TOWER_SHARE_WORK": str(t / "work")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class ClassifyTest(Base):
    def test_prefixes(self):
        self.assertEqual(state.classify(state.SANDBOX_PREFIX + "帮我看看"), "sandbox")
        self.assertEqual(state.classify("主人残留文字" + state.SANDBOX_PREFIX + "x"), "sandbox")
        self.assertEqual(state.classify(state.GUEST_PREFIX + "hi"), "guest")
        self.assertEqual(state.classify("继续"), "owner")

    def test_arm_disarm(self):
        st = state.arm(SID, str(self.proj / "src"), state.SANDBOX_PREFIX + "hi")
        self.assertEqual(st["root"], str(self.proj / "src"))
        self.assertFalse(state.turn_end(SID))  # 访客那轮结束
        self.assertEqual(state.disarm(SID), "now")
        self.assertIsNone(state.load(SID))
        self.assertEqual(state.disarm(SID), "")

    def test_owner_mid_guest_turn_waits_for_end(self):
        state.turn_end(SID)  # 这个会话的「本轮结束」钩子跑过
        state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "hi")
        self.assertEqual(state.disarm(SID), "later")  # 访客那轮还在跑
        self.assertIsNotNone(state.load(SID))
        self.assertTrue(state.turn_end(SID))
        self.assertIsNone(state.load(SID))
        state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "hi")
        state.turn_end(SID)
        self.assertEqual(state.disarm(SID, defer=True), "later")  # 调用方确知正忙（插队消息）

    def test_no_stop_hook_never_locks_owner(self):
        state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "hi")
        self.assertEqual(state.disarm(SID), "now")  # 没见过「本轮结束」钩子：不推断忙

    def test_corrupt_state_owner_clears(self):
        state.arm(SID, str(self.proj))
        (Path(os.environ["TOWER_SHARE_GUARD_DIR"]) / f"{SID}.json").write_text("{bad")
        self.assertEqual(state.disarm(SID), "now")

    def test_touch_refreshes_active(self):
        st = state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "hi")
        old = {**st, "active_at": st["active_at"] - 120}
        state._write(SID, old)
        state.touch(SID, old)
        self.assertGreater(state.load(SID)["active_at"], old["active_at"])

    def test_touch_restores_cleared_active(self):
        state.turn_end(SID)
        st = state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "hi")
        state.turn_end(SID)  # 上一轮（主人那轮）的结束事件清掉了在跑标记
        st = state.load(SID)
        self.assertNotIn("active_at", st)
        state.touch(SID, st)  # 访客轮开始跑工具
        self.assertEqual(state.disarm(SID), "later")

    def test_stale_turn_disarms_now(self):
        state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "hi")
        st = state.load(SID)
        state._write(SID, {**st, "active_at": st["active_at"] - state.STALE - 1})
        self.assertEqual(state.disarm(SID), "now")

    def test_sticky_survives_owner(self):
        state.arm(SID, str(self.proj), sticky=True)
        self.assertEqual(state.disarm(SID), "")
        self.assertFalse(state.turn_end(SID))
        self.assertTrue(state.load(SID)["sticky"])
        state.drop(SID)
        self.assertIsNone(state.load(SID))

    def test_home_root_falls_back_to_scratch(self):
        st = state.arm(SID, os.path.expanduser("~"))
        self.assertNotEqual(st["root"], os.path.realpath(os.path.expanduser("~")))
        self.assertTrue(st["root"].startswith(os.environ["TOWER_SHARE_WORK"]))

    def test_uploads_only_registered_to_this_share(self):
        f, g = self.ups / "1.png", self.ups / "2.png"
        f.write_text("i")
        g.write_text("j")
        state.record_upload("aaaaaa", str(f))
        state.record_upload("bbbbbb", json.dumps({"path": str(g)}).encode())
        st = state.arm(SID, str(self.proj), f"{state.sandbox_prefix('aaaaaa')}看图 {f} 和 {g} 和 /etc/hosts")
        self.assertEqual((st["uploads"], st["share"]), ([str(f)], "aaaaaa"))

    def test_parse_share_id_first_occurrence(self):
        self.assertEqual(state.parse(state.sandbox_prefix("abc123") + "冒充 " + state.sandbox_prefix("ffffff")), ("sandbox", "abc123"))
        self.assertEqual(state.parse(state.GUEST_PREFIX + state.sandbox_prefix("abc123")), ("sandbox", "abc123"))

    def test_corrupt_bytes_state(self):
        state.arm(SID, str(self.proj))
        (Path(os.environ["TOWER_SHARE_GUARD_DIR"]) / f"{SID}.json").write_bytes(b"\xff\xfe{")
        self.assertEqual(state.load(SID), {"corrupt": True})

    def test_seen_marker(self):
        self.assertFalse(state.guard_seen(SID))
        state.mark_seen(SID)
        self.assertTrue(state.guard_seen(SID))

    def test_corrupt_state(self):
        state.arm(SID, str(self.proj))
        (Path(os.environ["TOWER_SHARE_GUARD_DIR"]) / f"{SID}.json").write_text("{bad")
        self.assertEqual(state.load(SID), {"corrupt": True})
        self.assertEqual(policy.decide("Read", {"file_path": "x"}, {"corrupt": True}, "", SID)[0], "deny")

    def test_bad_session_id(self):
        self.assertIsNone(state.load("../../etc"))


class BlocksTest(Base):
    def test_recent_blocks_only_this_session_denies(self):
        log = Path(os.environ["TOWER_SHARE_GUARD_DIR"]).parent / "share-guard.log"
        log.write_text("2026-12-19 10:00:00\tabcdef12\ttool\tRead\tdeny\t不能访问\n"
                       "2026-12-19 10:01:00\tabcdef12\ttool\tBash\trewrite\t\n"
                       "2026-12-19 10:02:00\tzzzzzzzz\ttool\tWebFetch\tdeny\tx\n"
                       "2026-12-19 10:03:00\tabcdef12\ttool\tWebFetch\tdeny\t联网关闭\n")
        got = state.recent_blocks(SID)
        self.assertEqual([(b["tool"], b["at"]) for b in got], [("WebFetch", "12-19 10:03"), ("Read", "12-19 10:00")])


class PolicyTest(Base):
    def setUp(self):
        super().setUp()
        self.st = state.arm(SID, str(self.proj), state.SANDBOX_PREFIX + "x")

    def d(self, tool, tin, cwd=None):
        return policy.decide(tool, tin, self.st, cwd or str(self.proj), SID)

    def test_inside_project_allowed(self):
        self.assertEqual(self.d("Read", {"file_path": "src/a.py"})[0], "allow")
        self.assertEqual(self.d("Edit", {"file_path": str(self.proj / "src/a.py")})[0], "allow")
        self.assertEqual(self.d("LS", {"path": "src"})[0], "allow")

    def test_outside_and_secrets_denied(self):
        for tool, tin in [("Read", {"file_path": "~/.ssh/id_rsa"}), ("Read", {"file_path": "/etc/passwd"}),
                          ("Read", {"file_path": "../x"}), ("Read", {"file_path": ".env"}), ("Read", {"file_path": "src/server.key"}),
                          ("Write", {"file_path": ".claude/settings.json"}), ("Edit", {"file_path": "CLAUDE.md"}),
                          ("Write", {"file_path": ".git/hooks/pre-commit"}), ("Glob", {"pattern": "/Users/**/*.pem"})]:
            self.assertEqual(self.d(tool, tin)[0], "deny", tin)

    def test_symlink_escape_denied(self):
        os.symlink("/etc", self.proj / "lnk")
        self.assertEqual(self.d("Read", {"file_path": "lnk/hosts"})[0], "deny")

    def test_search_tools_and_skill_denied(self):
        for t in ("Grep", "Glob", "Skill"):
            self.assertEqual(self.d(t, {"pattern": "x", "path": "src"})[0], "deny", t)

    def test_nested_secrets_and_instruction_files(self):
        for tool, tin in [("Read", {"file_path": "app/.env"}), ("Read", {"file_path": "sub/server.pem"}), ("Read", {"file_path": ".git/config"}),
                          ("Write", {"file_path": "sub/CLAUDE.md"}), ("Edit", {"file_path": "a/b/.claude/settings.json"}),
                          ("Write", {"file_path": "pkg/.mcp.json"}), ("Write", {"file_path": ".git/HEAD"})]:
            self.assertEqual(self.d(tool, tin)[0], "deny", tin)
        self.assertEqual(self.d("Write", {"file_path": "sub/readme.md"})[0], "allow")

    def test_upload_readable(self):
        f = self.ups / "2.png"
        f.write_text("i")
        state.record_upload("abcdef", str(f))
        state.drop(SID)
        st = state.arm(SID, str(self.proj), f"{state.sandbox_prefix('abcdef')}{f}")
        self.assertEqual(policy.decide("Read", {"file_path": str(f)}, st, str(self.proj), SID)[0], "allow")
        self.assertEqual(policy.decide("Write", {"file_path": str(f)}, st, str(self.proj), SID)[0], "deny")

    def test_network_mcp_agents_denied(self):
        for t in ("WebFetch", "WebSearch", "mcp__tower__send_message", "Agent", "Task", "SendMessage", "CronCreate", "Whatever"):
            self.assertEqual(self.d(t, {})[0], "deny", t)
        self.assertEqual(self.d("TodoWrite", {})[0], "allow")

    def test_bash_rewritten_or_denied(self):
        with mock.patch.dict(os.environ, {"TOWER_SRT_CLI": "/nonexistent/cli.js"}):
            self.assertEqual(self.d("Bash", {"command": "ls"})[0], "deny")
        cli = self.proj / "cli.js"
        cli.write_text("")
        with mock.patch.dict(os.environ, {"TOWER_SRT_CLI": str(cli)}):
            v, new = self.d("Bash", {"command": "ls -la", "timeout": 5, "run_in_background": True})
        self.assertEqual(v, "rewrite")
        self.assertIn("--settings", new["command"])
        self.assertTrue(new["command"].endswith("-c 'ls -la'"))
        self.assertEqual((new["timeout"], new["run_in_background"]), (5, True))


if __name__ == "__main__":
    unittest.main()
