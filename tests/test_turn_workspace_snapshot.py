import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import test_mirror_server  # install Tower script paths
from tower_plugins.git_changes import workspace_dirty_snapshot as snapshot


class WorkspaceSnapshotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test", "-c",
                        "user.email=test@example.org", "commit", "--allow-empty", "-qm", "base"], check=True)

    def test_only_changes_since_start_including_new_and_deleted(self):
        order = self.root / "order.txt"
        order.write_text("initial")
        subprocess.run(["git", "-C", str(self.root), "add", "order.txt"], check=True)
        order.write_text("saving\n")
        (self.root / "obsolete").write_text("old\n")
        before = snapshot.dirty(self.root, "HEAD")
        order.write_text("submitted\n")
        (self.root / "obsolete").unlink()
        (self.root / "new").write_text("new\n")
        changes = snapshot.finish(self.root, "HEAD", before)
        self.assertEqual([x["file"] for x in changes], ["new", "obsolete", "order.txt"])
        lines = changes[-1]["hunks"][0]["lines"]
        self.assertEqual([x[:2] for x in lines], [["-", "saving"], ["+", "submitted"]])

    def test_no_diff_for_unchanged_ignored_or_private_files(self):
        (self.root / ".gitignore").write_text("ignored\n")
        before = snapshot.dirty(self.root, "HEAD")
        for name in ["ignored", ".env.local"]:
            (self.root / name).write_text("private")
        (self.root / "link").symlink_to(self.root / ".env.local")
        self.assertEqual(snapshot.finish(self.root, "HEAD", before), [])


    def test_workspace_result_and_tool_diff_share_one_summary(self):
        from tower_app.features.web.chat.mirror_bubbles import _bubble
        from tower_app.features.web.chat.mirror_diff import build

        diff = build("order", [{"os": 1, "ns": 1, "lines": [["-", "old"], ["+", "new"]]}])
        _, html = _bubble("ai", "", "完成", turn_changes=[diff], workspace_changes=[diff])
        self.assertEqual(html.count('class="turn-changes"'), 1)
        self.assertEqual(html.count('class="r p"'), 1)
        self.assertIn("本轮期间的工作区变化", html)
