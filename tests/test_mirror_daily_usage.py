"""mirror_daily_usage 单测：后台跑 ccusage daily 默认表并落盘，失败保留上一次好数据；启动先读盘再起一次线程；只留 daily/totals。subprocess 和文件都 mock，不真跑 bunx。"""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_daily_usage as u  # noqa: E402

DAILY = [{"period": "2026-11-13", "agent": "all", "inputTokens": 100, "totalCost": 1.5,
          "agents": [{"agent": "claude", "totalCost": 1.5}]}]
TOTALS = {"inputTokens": 100, "outputTokens": 20, "totalCost": 1.5, "unpricedModels": []}


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_CCUSAGE_DAILY": str(self.d / "d.json")})
        p.start()
        self.addCleanup(p.stop)
        u._snap.update({"data": None, "at": 0.0, "fail_at": 0.0})
        self.addCleanup(lambda: u._snap.update({"data": None, "at": 0.0, "fail_at": 0.0}))

    def run_refresh(self, out, code=0, exists=True):
        r = mock.Mock(stdout=out, returncode=code)
        with mock.patch("tower_plugins.quota.mirror_daily_usage.subprocess.run", return_value=r) as run, \
                mock.patch("pathlib.Path.exists", return_value=exists):
            return u.refresh(1000.0), run

    def test_refresh_writes_only_daily_and_totals(self):
        out = json.dumps({"daily": DAILY, "totals": TOTALS, "metadata": {"x": 1}})
        ok, run = self.run_refresh(out)
        self.assertTrue(ok)
        cmd = run.call_args[0][0]
        self.assertIn("daily", cmd)
        self.assertIn("--json", cmd)
        self.assertIn("--by-agent", cmd)
        self.assertIn("--timezone", cmd)
        self.assertNotIn("--offline", cmd)
        self.assertNotIn("--since", cmd)
        saved = json.loads((self.d / "d.json").read_text())
        self.assertEqual(saved["data"], {"daily": DAILY, "totals": TOTALS})
        self.assertEqual(saved["at"], 1000.0)

    def test_failure_keeps_last_good_data(self):
        self.run_refresh(json.dumps({"daily": DAILY, "totals": TOTALS}))
        for out, code in (("not json", 0), (json.dumps({"daily": []}), 0), ("", 1), (json.dumps({"totals": TOTALS}), 0)):
            with self.subTest(out=out, code=code):
                ok, _ = self.run_refresh(out, code=code)
                self.assertFalse(ok)
                self.assertEqual(u._snap["data"]["totals"], TOTALS)
                self.assertEqual(u._snap["at"], 1000.0)
                self.assertEqual(u._snap["fail_at"], 1000.0)

    def test_no_bunx_is_failure_and_never_runs(self):
        ok, run = self.run_refresh(json.dumps({"daily": DAILY, "totals": TOTALS}), exists=False)
        self.assertFalse(ok)
        self.assertEqual(u._snap["fail_at"], 1000.0)      # 采不了也要留失败时间
        run.assert_not_called()

    def test_empty_daily_is_valid_but_bad_totals_is_not(self):
        empty = {"daily": [], "totals": {"totalCost": 0}}
        ok, _ = self.run_refresh(json.dumps(empty))
        self.assertTrue(ok)                                # 合法无用量
        self.assertEqual(u._snap["data"], empty)
        self.run_refresh(json.dumps({"daily": DAILY, "totals": {"totalCost": 7}}))
        for bad in ({"daily": DAILY}, {"daily": DAILY, "totals": {}}, {"daily": DAILY, "totals": {"totalCost": True}},
                    {"daily": DAILY, "totals": {"totalCost": "1"}}, {"daily": DAILY, "totals": {"totalCost": None}},
                    {"daily": [], "totals": []}, [], "{}"):
            with self.subTest(bad=bad):
                ok, _ = self.run_refresh(json.dumps(bad) if not isinstance(bad, str) else bad)
                self.assertFalse(ok)
                self.assertEqual(u._snap["data"]["totals"]["totalCost"], 7)   # 坏数据不覆盖好数据

    def test_nonfinite_totals_rejected(self):
        self.run_refresh(json.dumps({"daily": DAILY, "totals": {"totalCost": 7}}))
        for raw in ('{"daily": [], "totals": {"totalCost": NaN}}', '{"daily": [], "totals": {"totalCost": Infinity}}'):
            with self.subTest(raw=raw):
                ok, _ = self.run_refresh(raw)
                self.assertFalse(ok)
                self.assertEqual(u._snap["data"]["totals"]["totalCost"], 7)

    def test_cache_write_is_atomic_and_leaves_no_temp(self):
        self.run_refresh(json.dumps({"daily": DAILY, "totals": TOTALS}))
        self.assertEqual([p.name for p in self.d.iterdir()], ["d.json"])
        self.assertEqual(json.loads((self.d / "d.json").read_text())["data"]["totals"], TOTALS)

    def test_timeout_is_failure(self):
        with mock.patch("tower_plugins.quota.mirror_daily_usage.subprocess.run", side_effect=TimeoutError), \
                mock.patch("pathlib.Path.exists", return_value=True):
            self.assertFalse(u.refresh(1000.0))

    def test_start_loads_file_and_starts_one_thread(self):
        (self.d / "d.json").write_text(json.dumps({"at": 500.0, "data": {"daily": DAILY, "totals": TOTALS}}))
        with mock.patch("tower_plugins.quota.mirror_daily_usage.threading.Thread") as th, \
                mock.patch.object(u, "_started", False):
            u.start()
            u.start()
        th.return_value.start.assert_called_once()
        self.assertEqual(u._snap["at"], 500.0)

    def test_daily_reports_age_and_stale(self):
        self.assertIsNone(u.daily(1000.0))
        self.run_refresh(json.dumps({"daily": DAILY, "totals": TOTALS}))
        d = u.daily(1000.0 + 60)
        self.assertEqual((d["at"], d["age"], d["stale"]), (1000.0, 60, False))
        self.assertTrue(u.daily(1000.0 + u.STALE + 1)["stale"])

    def test_daily_marks_failed_after_success(self):
        self.run_refresh(json.dumps({"daily": DAILY, "totals": TOTALS}))
        self.run_refresh("boom")
        self.assertTrue(u.daily(1000.0 + 1)["failed"])


if __name__ == "__main__":
    unittest.main()
