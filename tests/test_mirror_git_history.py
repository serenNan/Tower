"""mirror_git_history：只读提交历史列表、ref 标签、upstream、分页与 HEAD 冲突。全部在 TEMP 受控仓库里跑。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_history as mgh  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.realpath(self._tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "T")
        git(self.repo, "config", "commit.gpgsign", "false")

    def commit(self, msg):
        git(self.repo, "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def test_clamps(self):
        self.assertEqual(mgh.clamp_limit("abc"), mgh.DEFAULT_LIMIT)
        self.assertEqual(mgh.clamp_limit(0), 1)
        self.assertEqual(mgh.clamp_limit(10 ** 9), mgh.MAX_LIMIT)
        self.assertEqual(mgh.clamp_offset(-5), 0)
        self.assertEqual(mgh.clamp_offset(None), 0)

    def test_missing_dir_and_non_repo_report_error(self):
        self.assertEqual(mgh.list_log(self.repo + "/nope")["error"], "目录不存在")
        with tempfile.TemporaryDirectory() as plain:
            r = mgh.list_log(plain)
            self.assertTrue(r["error"])
            self.assertEqual(r["commits"], [])
            self.assertEqual(mgh.current_head(plain), "")

    def test_empty_repo_is_empty_state_not_error(self):
        r = mgh.list_log(self.repo)
        self.assertIsNone(r["error"])
        self.assertEqual((r["commits"], r["branch"], r["head"]), ([], "main", ""))
        self.assertEqual(mgh.current_head(self.repo), "")

    def test_list_with_head_ref_tags_and_branch(self):
        c1 = self.commit("first")
        git(self.repo, "tag", "v1")
        git(self.repo, "tag", "-a", "v2", "-m", "annotated")
        c2 = self.commit("second")
        r = mgh.list_log(self.repo)
        self.assertEqual((r["branch"], r["detached"], r["head"], r["more"]), ("main", False, c2, False))
        self.assertEqual([c["sha"] for c in r["commits"]], [c2, c1])
        top, bottom = r["commits"]
        self.assertEqual(top["subject"], "second")
        self.assertEqual(top["parents"], [c1])
        self.assertEqual(top["refs"][0], {"name": "HEAD", "kind": "head"})
        self.assertIn({"name": "main", "kind": "local"}, top["refs"])
        # 附注 tag 要归到它指向的 commit，而不是 tag 对象
        self.assertEqual({(x["name"], x["kind"]) for x in bottom["refs"]}, {("v1", "tag"), ("v2", "tag")})
        self.assertEqual(bottom["parents"], [])

    def test_pagination_offset_and_next_offset(self):
        shas = [self.commit(f"c{i}") for i in range(5)]
        p1 = mgh.list_log(self.repo, limit=2)
        self.assertEqual([c["sha"] for c in p1["commits"]], [shas[4], shas[3]])
        self.assertTrue(p1["more"])
        self.assertEqual(p1["next_offset"], 2)
        p3 = mgh.list_log(self.repo, limit=2, offset=4, head=p1["head"])
        self.assertEqual([c["sha"] for c in p3["commits"]], [shas[0]])
        self.assertFalse(p3["more"])
        self.assertIsNone(p3["next_offset"])

    def test_stale_head_snapshot_returns_conflict(self):
        old = self.commit("a")
        new = self.commit("b")
        r = mgh.list_log(self.repo, head=old)
        self.assertTrue(r["conflict"])
        self.assertEqual((r["head"], r["commits"]), (new, []))

    def test_detached_head_has_no_branch(self):
        c1 = self.commit("a")
        self.commit("b")
        git(self.repo, "checkout", "-q", "--detach", c1)
        r = mgh.list_log(self.repo)
        self.assertTrue(r["detached"])
        self.assertEqual(r["branch"], "")
        self.assertEqual(r["head"], c1)

    def test_upstream_ahead_behind_from_local_refs(self):
        self.commit("base")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.repo, "config", "remote.origin.url", self.repo)
        git(self.repo, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        git(self.repo, "config", "branch.main.remote", "origin")
        git(self.repo, "config", "branch.main.merge", "refs/heads/main")
        self.commit("local1")
        self.commit("local2")
        r = mgh.list_log(self.repo)
        self.assertEqual(r["upstream"], {"name": "origin/main", "ahead": 2, "behind": 0})
        top = r["commits"][-1]
        self.assertIn({"name": "origin/main", "kind": "remote"}, top["refs"])

    def test_no_upstream_is_none(self):
        self.commit("a")
        self.assertIsNone(mgh.list_log(self.repo)["upstream"])

    def test_only_current_head_reachable_commits(self):
        self.commit("base")
        git(self.repo, "checkout", "-q", "-b", "other")
        self.commit("only-other")
        git(self.repo, "checkout", "-q", "main")
        subjects = [c["subject"] for c in mgh.list_log(self.repo)["commits"]]
        self.assertEqual(subjects, ["base"])


class ParseTest(unittest.TestCase):
    def test_deco_refs_dedup_and_kind_inference(self):
        refmap = {"abc": [{"name": "main", "kind": "local"}]}
        refs = mgh._deco_refs("HEAD -> main, origin/main, tag: v1, main, feature", "abc", refmap, "abc")
        got = [(r["name"], r["kind"]) for r in refs]
        self.assertEqual(got[0], ("HEAD", "head"))
        self.assertEqual(got.count(("main", "local")), 1)
        self.assertIn(("origin/main", "remote"), got)
        self.assertIn(("v1", "tag"), got)
        self.assertIn(("feature", "local"), got)

    def test_parse_log_skips_short_records(self):
        good = "\x01" + "\x00".join(["s" * 40, "sss", "p1 p2", "A", "a@x", "2026-01-01T00:00:00Z", "subj", ""]) + "\n"
        rows = mgh._parse_log(good + "\x01bad\x00record\n", "other", {})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["parents"], ["p1", "p2"])
        self.assertEqual(rows[0]["refs"], [])

    def test_oid_re(self):
        self.assertTrue(mgh.OID_RE.match("a" * 40))
        self.assertTrue(mgh.OID_RE.match("0" * 64))
        for bad in ("HEAD", "A" * 40, "a" * 39, "a" * 40 + "\n"[:0] + "x"):
            self.assertIsNone(mgh.OID_RE.match(bad))


if __name__ == "__main__":
    unittest.main()
