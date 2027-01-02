"""单开沙箱会话：起会话（终端命令全 mock）、常驻状态、原会话能看到、撤销时关会话。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.share import api
from tower_plugins.share.guard import session, state
from tests.test_share_sandbox import Base


class SpawnTest(Base):
    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(os.path.realpath(t.name))
        p = mock.patch.dict(os.environ, {"TOWER_SHARE_GUARD_DIR": str(self.root / "guard")})
        p.start()
        self.addCleanup(p.stop)
        self.calls = []

        def herdr(run, *args):
            self.calls.append(args)
            if args[:2] == ("tab", "create"):
                return {"tab": {"tab_id": "w1:t9"}, "root_pane": {"pane_id": "w1:p9"}}
            return {}
        for target, val in ((session, "_herdr"),):
            m = mock.patch.object(target, val, side_effect=herdr)
            m.start()
            self.addCleanup(m.stop)
        from tower_plugins.share import api as share_api
        m = mock.patch.object(share_api, "sandbox_not_ready", return_value=None)
        m.start()
        self.addCleanup(m.stop)
        m = mock.patch.object(session, "wait_seen", return_value=True)
        m.start()
        self.addCleanup(m.stop)
        m = mock.patch.object(session, "workdir", return_value=(str(self.root / "wd"), "空目录"))
        m.start()
        self.addCleanup(m.stop)
        m = mock.patch.object(session.os, "access", return_value=True)
        m.start()
        self.addCleanup(m.stop)
        (self.root / "wd").mkdir()
        self.panes = {"w1:p1": {**self.pane, "cwd": str(self.root), "workspace_id": "w1"}}

    def test_spawn_arms_sticky_and_runs_with_env(self):
        got = session.spawn(self.panes["w1:p1"], "测试")
        self.assertEqual((got["id"], got["agent"]), ("w1:p9", "claude"))
        st = state.load(got["sid"])
        self.assertTrue(st["sticky"])
        self.assertEqual(st["root"], str(self.root / "wd"))
        run = [c for c in self.calls if c[:2] == ("pane", "run")][0]
        self.assertIn("TOWER_SHARE_GUARD_STICKY=", run[3])
        self.assertIn(f"--session-id {got['sid']}", run[3])

    def test_guard_not_loaded_closes_pane(self):
        with mock.patch.object(session, "wait_seen", return_value=False):
            self.assertIn("没生效", session.spawn(self.panes["w1:p1"], "x"))
        self.assertIn(("pane", "close", "w1:p9"), [c[:3] for c in self.calls])
        self.assertEqual(list((self.root / "guard").glob("*.json")), [])

    def test_tab_failure_cleans_state(self):
        with mock.patch.object(session, "_herdr", return_value=None):
            self.assertIsInstance(session.spawn(self.panes["w1:p1"], "x"), str)
        self.assertEqual(list((self.root / "guard").glob("*.json")), [])

    def test_api_create_list_revoke(self):
        code, out = api.create({"pane": "w1:p1", "mode": "interactive", "exec_policy": "direct", "access": "session"},
                               find_pane=self.panes.get)
        self.assertEqual(code, 201, out)
        s = out["share"]
        self.assertEqual((s["pane_id"], s["origin_pane"], s["access"]), ("w1:p9", "w1:p1", "session"))
        self.assertEqual([x["id"] for x in api.list_shares("w1:p1")[1]["shares"]], [s["id"]])
        sid = s["session_identity"].split(":", 1)[1]
        self.assertIsNotNone(state.load(sid))
        self.assertEqual(api.revoke({"id": s["id"]})[0], 200)
        self.assertIn(("pane", "close", "w1:p9"), self.calls)
        self.assertIsNone(state.load(sid))


if __name__ == "__main__":
    unittest.main()
