"""Git 改动路由：路径匹配、会话隔离、错误原因、列表不带 patch、快照签名 409、契约字段与 Server-Timing。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_changes_api as api

import tower_plugins.git_changes.mirror_git_snapshot as snap


def listed(cwd="/wt/a", sig="s1", **kw):
    out = {"root": cwd, "branch": "main", "head": "a" * 40, "detached": False,
           "is_main_worktree": False, "sig": sig, "error": None, "incomplete": False,
           "taken_at": 1, "staged": [], "unstaged": [{"path": "x.txt", "status": "M"}], "untracked": []}
    out.update(kw)
    return out


META = dict(hit=False, stale=False, took_ms=5.0, fingerprint_ms=1.0, built_ms=4.0)


class RouteTest(unittest.TestCase):
    def test_match_shapes(self):
        # 真服务器传进来的是 url 路径（已去掉 ?sig），签名从 self.path 的 query 读
        self.assertEqual(api.match("/s/w3J%3ApB0/gitchanges"), ("w3J:pB0", None, None))
        self.assertEqual(api.match("/s/w3J%3ApB0/gitchanges/unstaged/a%20b.txt"),
                         ("w3J:pB0", "unstaged", ("a b.txt", None)))
        self.assertEqual(api.match("/s/w3J%3ApB0/gitchanges/staged/src/x.py"), ("w3J:pB0", "staged", ("src/x.py", None)))
        self.assertIsNone(api.match("/s/w3J%3ApB0/diff"))


class GetTest(unittest.TestCase):
    def setUp(self):
        snap.clear()
        from tests import gitpanes
        gitpanes.install(self, {"A": "/wt/a", "B": "/wt/b", "Z": None})
        self.enterContext(mock.patch.object(api, "_shared", return_value={"n": 2, "panes": ["A", "B"]}))
        self.enterContext(mock.patch.object(snap, "get", side_effect=lambda cwd, build, **kw: (listed(cwd), dict(META))))
        self.enterContext(mock.patch.object(snap, "peek", return_value=None))

    def test_list_has_no_hunks_and_contract_fields(self):
        code, body, _ctype, headers = api.get("A", None, None)
        d = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(d["root"], "/wt/a")
        self.assertNotIn("hunks", body)
        for key in ("state", "error_code", "complete", "limit_hit", "taken_at", "taken_ago_ms",
                    "budget_ms", "git_calls", "shared", "upstream", "cache", "timing_ms"):
            self.assertIn(key, d)
        self.assertEqual((d["state"], d["error_code"]), ("ok", "none"))
        self.assertIn("Server-Timing", headers)

    def test_sessions_are_isolated_with_shared_worktree_info(self):
        _, body_a, _, _ = api.get("A", None, None)
        _, body_b, _, _ = api.get("B", None, None)
        self.assertEqual(json.loads(body_a)["root"], "/wt/a")
        self.assertEqual(json.loads(body_b)["root"], "/wt/b")

    def test_missing_cwd_reports_reason_not_clean(self):
        code, body, _, headers = api.get("Z", None, None)
        d = json.loads(body)
        self.assertTrue(d["error"])
        self.assertEqual((d["staged"], d["unstaged"], d["untracked"]), ([], [], []))
        self.assertEqual((d["state"], d["error_code"], d["complete"]), ("error", "no_transcript", False))
        self.assertIn("Server-Timing", headers)

    def test_error_listing_marks_state_and_code(self):
        with mock.patch.object(snap, "get", return_value=(listed(error="不是 Git 仓库"), dict(META))):
            d = json.loads(api.get("A", None, None)[1])
        self.assertEqual((d["state"], d["error_code"], d["complete"]), ("error", "not_git", False))

    def test_timeout_over_budget_returns_504(self):
        slow = dict(META, took_ms=4000.0)
        with mock.patch.object(snap, "get", return_value=(listed(), slow)):
            code, body, _, _ = api.get("A", None, None)
        d = json.loads(body)
        self.assertEqual(code, 504)
        self.assertEqual((d["state"], d["error_code"]), ("stale", "timeout"))

    def test_busy_without_previous_snapshot_is_not_clean(self):
        with mock.patch.object(snap, "get", return_value=(None, dict(META, skipped=True))):
            code, body, _, _ = api.get("A", None, None)
        d = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual((d["state"], d["error_code"], d["complete"]), ("error", "busy", False))

    def test_patch_passes_sig_and_surfaces_409(self):
        calls = {}

        def fake_patch(cwd, group, path, sig, listed=None, refresh=None):
            calls.update(cwd=cwd, group=group, path=path, sig=sig)
            return {"file": path, "status": 409, "error": "改动已变化，请刷新列表"}

        with mock.patch.object(api.gc, "file_patch", side_effect=fake_patch):
            code, body, _, _ = api.get("A", "unstaged", ("x.txt", "s1"))
        self.assertEqual(code, 409)
        self.assertEqual(calls, {"cwd": "/wt/a", "group": "unstaged", "path": "x.txt", "sig": "s1"})


class RoutesIntegrationTest(unittest.TestCase):
    """真跑 SessRoutes._get_session：查询串里的 sig 要真的传进 file_patch，409 与 Server-Timing 原样回。"""

    def test_query_sig_reaches_patch_and_409_propagates(self):
        import tower_app.features.web.core.mirror_routes_s as mirror_routes_s
        snap.clear()
        seen = {}

        class Fake(mirror_routes_s.SessRoutes):
            def __init__(self, path):
                self.path = path
                self.replies = []

            def _pane(self, pid, **_):
                return {"id": pid} if pid == "w3T:pA" else None

            def reply(self, code, body, ctype="", csp=None, **kw):
                self.replies.append((code, body, kw))

        from tests import gitpanes
        gitpanes.install(self, {"w3T:pA": "/wt/a"})
        with mock.patch.object(snap, "peek", return_value=None), \
             mock.patch.object(api.gc, "file_patch", side_effect=lambda cwd, g, p, sig, **kw: (seen.update(sig=sig) or
                                                                                             {"file": p, "status": 409, "error": "变动"})):
            fake = Fake("/s/w3T%3ApA/gitchanges/staged/x.txt?sig=s9")
            mirror_routes_s.SessRoutes._get_session(fake, "/s/w3T%3ApA/gitchanges/staged/x.txt", "tok")
        self.assertEqual(seen["sig"], "s9")
        code, body, kw = fake.replies[0]
        self.assertEqual(code, 409)
        headers = dict(kw.get("extra") or [])
        self.assertIn("Server-Timing", headers)


if __name__ == "__main__":
    unittest.main()
