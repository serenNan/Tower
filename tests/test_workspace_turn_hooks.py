import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from tests import test_mirror_server
from tower_plugins.git_changes import workspace_turn_hooks as hooks


class HooksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo = self.base / "main"
        self.tree = self.base / "tree"
        self.transcript = self.base / "session.jsonl"
        self.transcript.touch()
        self.store = self.base / "cache"
        env = patch.dict(os.environ, {"TOWER_TURN_CACHE": str(self.store)})
        env.start()
        self.addCleanup(env.stop)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "order").write_text("old\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(self.tree))

    def git(self, cwd, *args):
        subprocess.run(["git", "-C", str(cwd), *args], check=True)

    def event(self, action, sid="session-a", root=None):
        hooks.handle(action, dict(cwd=str(root or self.tree), session_id=sid,
                                  transcript_path=str(self.transcript)))

    def reply(self):
        stamp = datetime.now(timezone.utc).isoformat()
        with self.transcript.open("a") as f:
            print(json.dumps(dict(type="assistant", timestamp=stamp, message=dict(
                content=[dict(type="text", text="done")]))), file=f)
        return stamp

    def test_capture_real_script_and_map_to_exact_reply(self):
        (self.tree / "order").write_text("already dirty\n")
        self.event("start")
        subprocess.run(["sh", "-c", "printf 'new\\n' > order"], cwd=self.tree, check=True)
        stamp = self.reply()
        self.event("stop")
        data = hooks.for_session("session-a")
        diff = data[hooks.reply_key(stamp, "done")][0]
        self.assertEqual([line[:2] for line in diff["hunks"][0]["lines"]],
                         [["-", "already dirty"], ["+", "new"]])
        self.assertFalse(hooks.for_session("session-b"))

    def test_main_worktree_and_overlap(self):
        self.event("start", root=self.repo)
        self.assertFalse(self.store.exists())
        self.event("start")
        self.event("start", "session-b")
        (self.tree / "order").write_text("changed")
        self.reply()
        self.event("stop")
        self.event("stop", "session-b")
        self.assertFalse(hooks.for_session("session-a"))
        self.assertFalse(hooks.for_session("session-b"))


    def test_shell_edit_displayed_in_normal_bubbles(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        from tower_app.features.web.chat.mirror_transcript_parse import _parse

        self.event("start")
        subprocess.run(["sh", "-c", "printf new > order"], cwd=self.tree, check=True)
        self.reply()
        self.event("stop")
        rows = _parse(self.transcript.read_bytes().splitlines())
        pages = mirror_sessions._bubbles(rows, {"id": "test", "sid": "session-a", "agent": "claude"})
        self.assertIn("本轮期间的工作区变化", pages[-1][1])
        self.assertIn("new", pages[-1][1])
        self.assertNotIn("本轮期间的工作区变化", mirror_sessions._bubbles(
            rows, {"id": "test", "sid": "someone-else", "agent": "claude"})[-1][1])
