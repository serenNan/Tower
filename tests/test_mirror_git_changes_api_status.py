"""status v2 契约边界：零计数只在成功快照出现、超 10000 项 / 1.5MB 置 limit_hit、错误码逐情形。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_payload as payload


def listed(**kw):
    out = {"root": "/r", "branch": "main", "head": "a" * 40, "detached": False,
           "is_main_worktree": True, "sig": "s", "error": None, "incomplete": False,
           "taken_at": 1, "staged": [], "unstaged": [], "untracked": [], "git_calls": 0}
    out.update(kw)
    return out


META = dict(hit=False, stale=False, took_ms=3.0, fingerprint_ms=1.0, built_ms=2.0)


class CodeTest(unittest.TestCase):
    def test_mapping_is_stable(self):
        cases = {"不是 Git 仓库": "not_git", "fatal: not a git repository": "not_git",
                 "目录不存在": "path_missing", "权限或仓库归属异常": "permission",
                 "index.lock 存在": "busy", "Git 超时": "timeout", "其它怪问题": "internal"}
        for text, code in cases.items():
            self.assertEqual(payload.error_code(text), code, text)


class EnvelopeTest(unittest.TestCase):
    def test_clean_snapshot_may_show_zero(self):
        body = payload.envelope(listed(), META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertEqual((body["state"], body["complete"], body["limit_hit"]), ("ok", True, False))
        self.assertEqual(sum(len(body[g]) for g in payload.GROUPS), 0)

    def test_not_git_never_shows_zero_counts(self):
        body = payload.envelope(listed(error="不是 Git 仓库"), META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertEqual((body["state"], body["error_code"], body["complete"]), ("error", "not_git", False))

    def test_incomplete_is_not_complete(self):
        body = payload.envelope(listed(error="权限不足", incomplete=True,
                                       unstaged=[{"path": "a", "status": "M"}]), META, "/r",
                                {"n": 1, "panes": []}, 3000)
        self.assertEqual((body["state"], body["complete"]), ("stale", False))

    def test_unknown_working_tree_does_not_mean_expired(self):
        body = payload.envelope(listed(unknown=True), META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertEqual((body["state"], body["complete"]), ("ok", True))
        self.assertEqual(body["cache"], {"hit": False, "stale": False})
        self.assertNotIn("unknown", body)

    def test_over_10000_entries_sets_limit_hit_and_truncates(self):
        big = listed(unstaged=[{"path": f"f{i}", "status": "M"} for i in range(10001)])
        body = payload.envelope(big, META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertTrue(body["limit_hit"])
        self.assertFalse(body["complete"])
        self.assertEqual(len(body["unstaged"]), 10000)
        self.assertLess(len(json.dumps(body).encode()), payload.PAYLOAD_CAP)

    def test_payload_cap_trims_even_under_entry_limit(self):
        rows = [{"path": f"{'x' * 300}/{i}", "status": "M"} for i in range(6000)]
        body = payload.envelope(listed(unstaged=rows), META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertTrue(body["limit_hit"])
        self.assertLessEqual(len(json.dumps(body).encode()), payload.PAYLOAD_CAP * 1.02)

    def test_missing_shape_matches_success_shape(self):
        body = payload.missing("w3X:p9", 0.0, 3000)
        ok = payload.envelope(listed(), META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertEqual(set(body), set(ok))

    def test_timing_header_only_numeric(self):
        body = payload.envelope(listed(), META, "/r", {"n": 1, "panes": []}, 3000)
        header = payload.timing_header(body)
        self.assertIn("fingerprint;dur=", header)
        self.assertTrue(all(";" in p for p in header.split(", ")))

    def test_upstream_passthrough_or_null(self):
        body = payload.envelope(listed(upstream={"name": "origin/main", "ahead": 2, "behind": 1}),
                                META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertEqual(body["upstream"], {"name": "origin/main", "ahead": 2, "behind": 1})
        body = payload.envelope(listed(), META, "/r", {"n": 1, "panes": []}, 3000)
        self.assertIsNone(body["upstream"])


if __name__ == "__main__":
    unittest.main()
