"""mirror_docs_index 单测：线 -> 最新讲解页链接。要求「#编号 」带空格、晚于 created、仓库不在 /f/ 栏目里就没有入口。"""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_docs_index as dix  # noqa: E402


class TestDocUrl(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = Path(t.name) / "repo"
        self.h = self.repo / ".local" / "handoff"
        self.h.mkdir(parents=True)
        p = mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"dock": str(self.h)})})
        p.start()
        self.addCleanup(p.stop)
        dix._cache.clear()
        self.task = {"id": 7, "repo": str(self.repo), "created": time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 3600))}

    def page(self, name, age):
        f = self.h / name
        f.write_text("x")
        os.utime(f, (time.time() - age, time.time() - age))

    def test_newest_after_created_wins_and_url_encoded(self):
        self.page("#7 旧方案.html", 600)
        self.page("#7 新 方案.html", 60)
        self.assertEqual(dix.doc_url(self.task), "/f/dock/%237%20%E6%96%B0%20%E6%96%B9%E6%A1%88.html")

    def test_prefix_needs_space_and_older_than_created_excluded(self):
        self.page("#70 别的线.html", 60)
        self.page("#7线.html", 60)
        self.page("#7 编号复用前的旧线.html", 7200)
        self.assertIsNone(dix.doc_url(self.task))

    def test_repo_outside_allowed_roots_has_no_link(self):
        self.page("#7 方案.html", 60)
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"dock": "/nonexistent"})}):
            dix._cache.clear()
            self.assertIsNone(dix.doc_url(self.task))

    def test_worktree_repo_maps_back_and_result_cached(self):
        self.page("#7 方案.html", 60)
        wt = {**self.task, "repo": str(self.repo) + "/.claude/worktrees/x"}
        self.assertTrue(dix.doc_url(wt).startswith("/f/dock/"))
        for f in self.h.iterdir():
            f.unlink()
        self.assertTrue(dix.doc_url(wt).startswith("/f/dock/"))  # 5 秒内复用


if __name__ == "__main__":
    unittest.main()
