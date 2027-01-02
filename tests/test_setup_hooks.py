"""setup_hooks：hooks JSON 的装/卸/状态与 Codex 信任判定。配置文件全在 TEMP。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.sessions.setup import setup_hooks as hooks

ITEM = {"script": "skills/x/todo_hook.py", "marker": "todo_hook"}
VALUES = {"script": "/r/skills/x/todo_hook.py", "python": "/usr/bin/py", "repo": "/r"}
ENTRIES = [{"event": "PostToolUse", "matcher": "TodoWrite", "args": ["--post"]},
           {"event": "Stop", "args": []}]


class HooksCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"TMPDIR": str(self.dir / "bk")})
        env.start()
        self.addCleanup(env.stop)
        self.file = self.dir / "settings.json"
        self.conf = {"file": str(self.file), "key": "hooks", "entries": ENTRIES}

    def load(self):
        return json.loads(self.file.read_text())


class MatchTest(unittest.TestCase):
    def test_hook_matches(self):
        mine = {"hooks": [{"command": "python /r/skills/x/todo_hook.py"}]}
        self.assertTrue(hooks.hook_matches(mine, ITEM))
        self.assertTrue(hooks.hook_matches({"hooks": [{"command": "x"}]}, {}, cmd="x"))
        self.assertFalse(hooks.hook_matches({"hooks": [{"command": "other.sh"}]}, ITEM))
        for junk in (None, "str", {"hooks": None}, {"hooks": ["str", {"command": None}]}):
            self.assertFalse(hooks.hook_matches(junk, ITEM))

    def test_empty_marks_never_match(self):
        self.assertFalse(hooks.hook_matches({"hooks": [{"command": "anything"}]}, {}))


class ApplyRemoveTest(HooksCase):
    def test_apply_adds_groups_keeping_user_hooks(self):
        user = {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]}
        self.file.write_text(json.dumps({"hooks": {"Stop": [user]}, "model": "x"}))
        changes, notes = hooks.apply("claude", ITEM, self.conf, VALUES, False)
        self.assertEqual((changes, notes), (["claude: hooks.PostToolUse", "claude: hooks.Stop"], []))
        data = self.load()
        self.assertEqual(data["model"], "x")
        self.assertEqual(data["hooks"]["Stop"][0], user)
        self.assertEqual(len(data["hooks"]["Stop"]), 2)
        post = data["hooks"]["PostToolUse"][0]
        self.assertEqual(post["matcher"], "TodoWrite")
        self.assertIn("/r/skills/x/todo_hook.py", post["hooks"][0]["command"])
        self.assertIn("--post", post["hooks"][0]["command"])
        self.assertNotIn("matcher", data["hooks"]["Stop"][1])

    def test_apply_idempotent_and_dry_run(self):
        self.assertEqual(len(hooks.apply("claude", ITEM, self.conf, VALUES, True)[0]), 2)
        self.assertFalse(self.file.exists())
        hooks.apply("claude", ITEM, self.conf, VALUES, False)
        before = self.file.read_text()
        self.assertEqual(hooks.apply("claude", ITEM, self.conf, VALUES, False), ([], []))
        self.assertEqual(self.file.read_text(), before)

    def test_apply_replaces_non_dict_hooks_value(self):
        self.file.write_text(json.dumps({"hooks": None}))
        hooks.apply("claude", ITEM, self.conf, VALUES, False)
        self.assertEqual(set(self.load()["hooks"]), {"PostToolUse", "Stop"})

    def test_remove_drops_only_ours_and_prunes_empty_events(self):
        user = {"hooks": [{"type": "command", "command": "mine.sh"}]}
        self.file.write_text(json.dumps({"hooks": {"Stop": [user]}}))
        hooks.apply("claude", ITEM, self.conf, VALUES, False)
        changes, _ = hooks.remove("claude", ITEM, self.conf, False)
        self.assertEqual(sorted(changes), ["claude: hooks.PostToolUse", "claude: hooks.Stop"])
        self.assertEqual(self.load()["hooks"], {"Stop": [user]})
        self.assertEqual(hooks.remove("claude", ITEM, self.conf, False), ([], []))

    def test_remove_dry_run_keeps_file(self):
        hooks.apply("claude", ITEM, self.conf, VALUES, False)
        before = self.file.read_text()
        self.assertTrue(hooks.remove("claude", ITEM, self.conf, True)[0])
        self.assertEqual(self.file.read_text(), before)


class StateTest(HooksCase):
    def test_installed_counts_entries(self):
        self.assertEqual(hooks.installed("claude", ITEM, self.conf), (False, "0/2"))
        self.file.write_text(json.dumps({"hooks": {"Stop": [
            {"hooks": [{"type": "command", "command": "py /r/skills/x/todo_hook.py"}]}]}}))
        self.assertEqual(hooks.state("claude", ITEM, self.conf), (False, "1/2"))
        hooks.apply("claude", ITEM, self.conf, VALUES, False)
        self.assertEqual(hooks.installed("claude", ITEM, self.conf), (True, "2/2"))

    def test_corrupt_file_reports_zero(self):
        self.file.write_text("{bad")
        self.assertEqual(hooks.installed("claude", ITEM, self.conf), (False, "0/2"))


class TrustStateTest(HooksCase):
    def setUp(self):
        super().setUp()
        self.trust = self.dir / "config.toml"
        self.conf["trust_file"] = str(self.trust)

    def keys(self):
        return [f"{self.file}:post_tool_use:0:0", f"{self.file}:stop:0:0"]

    def test_not_applicable_without_trust_file(self):
        self.assertEqual(hooks.trust_state(ITEM, {**self.conf, "trust_file": ""}), "n/a")

    def test_pending_when_no_state_or_not_installed(self):
        hooks.apply("codex", ITEM, self.conf, VALUES, False)
        self.assertEqual(hooks.trust_state(ITEM, self.conf), "pending")  # trust 文件不存在 = 没登记
        self.trust.write_text('[hooks.state."/other:stop:0:0"]\ntrusted_hash = "a"\n')
        self.assertEqual(hooks.trust_state(ITEM, self.conf), "pending")

    def test_recorded_only_when_every_group_registered(self):
        hooks.apply("codex", ITEM, self.conf, VALUES, False)
        k1, k2 = self.keys()
        self.trust.write_text(f'[hooks.state."{k1}"]\ntrusted_hash = "a"\n')
        self.assertEqual(hooks.trust_state(ITEM, self.conf), "pending")
        self.trust.write_text(f'[hooks.state."{k1}"]\ntrusted_hash = "a"\n\n[hooks.state."{k2}"]\ntrusted_hash = "b"\n')
        self.assertEqual(hooks.trust_state(ITEM, self.conf), "recorded")

    def test_unknown_when_config_unreadable(self):
        hooks.apply("codex", ITEM, self.conf, VALUES, False)
        self.trust.write_text("[[[ not toml")
        self.assertEqual(hooks.trust_state(ITEM, self.conf), "unknown")


if __name__ == "__main__":
    unittest.main()
