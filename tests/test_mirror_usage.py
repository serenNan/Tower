"""mirror_usage 单测：额度读缓存（缺字段用 lastGoodData、过期标灰）、ccusage 汇总今天/本月、失败保留旧值、一行 HTML 的颜色档和重置时间。subprocess 和文件都 mock，不真跑 bunx。"""
import json, os, sys, tempfile, time, unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_usage as u  # noqa: E402


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": str(self.d / "q.json"), "TOWER_MIRROR_USAGE": str(self.d / "u.json")})
        p.start()
        self.addCleanup(p.stop)
        u._cost.clear()
        self.addCleanup(u._cost.clear)

    def cache(self, data, ts=None, good=None):
        (self.d / "q.json").write_text(json.dumps({"data": data, "timestamp": (ts or time.time()) * 1000, "lastGoodData": good or {}}))

    def test_quota_fallback_and_stale(self):
        now = time.time()
        self.cache({"fiveHour": None, "sevenDay": 5}, ts=now - 40 * 60, good={"fiveHour": 6})
        q = u.quota(now)
        self.assertEqual((q["five"], q["seven"], q["stale"]), (6, 5, True))
        self.assertAlmostEqual(q["age"], 40 * 60, delta=5)

    def test_quota_missing_or_broken(self):
        self.assertIsNone(u.quota())
        (self.d / "q.json").write_text("{bad")
        self.assertIsNone(u.quota())
        self.cache({})
        self.assertIsNone(u.quota())

    def test_sum(self):
        daily = [{"period": "2026-10-17", "totalCost": 100.0}, {"period": "2026-10-18", "totalCost": 22.456}, {"date": "2026-10-01"}]
        self.assertEqual(u._sum(daily, "2026-10-18"), {"today": 22.46, "month": 122.46, "day": "2026-10-18"})

    def run_refresh(self, out, exists=True):
        r = mock.Mock(stdout=out)
        with mock.patch("tower_plugins.quota.mirror_usage.subprocess.run", return_value=r) as run, mock.patch("pathlib.Path.exists", return_value=exists):
            return u.refresh(datetime(2026, 10, 18, 12).timestamp()), run

    def test_refresh_ok_writes_file_and_keeps_on_failure(self):
        ok, run = self.run_refresh(json.dumps({"daily": [{"period": "2026-10-18", "totalCost": 5}]}))
        self.assertTrue(ok)
        self.assertIn("20261001", run.call_args[0][0])
        self.assertNotIn("--offline", run.call_args[0][0])  # 离线价目表没有新模型，会算成 0 元
        self.assertEqual(json.loads((self.d / "u.json").read_text())["month"], 5)
        ok, _ = self.run_refresh("not json")
        self.assertFalse(ok)
        self.assertEqual(u._cost["month"], 5)
        ok, run = self.run_refresh("{}", exists=False)
        self.assertFalse(ok)
        run.assert_not_called()

    def test_start_loads_file(self):
        (self.d / "u.json").write_text(json.dumps({"today": 1, "month": 2, "day": "x"}))
        with mock.patch("threading.Thread") as th:
            u.start()
        th.return_value.start.assert_called_once()
        self.assertEqual(u._cost["month"], 2)

    def test_line_empty_and_colors(self):
        self.assertEqual(u.line(), "")
        now = datetime(2026, 10, 18, 12).astimezone()
        later = now.replace(hour=15).astimezone().isoformat()
        nextday = now.replace(day=24).astimezone().isoformat()
        self.cache({"fiveHour": 85, "sevenDay": 55, "fiveHourResetAt": later, "sevenDayResetAt": nextday}, ts=now.timestamp())
        u._cost.update({"today": 22.5, "month": 300.4, "day": "2026-10-18"})
        h = u.line(now.timestamp())
        self.assertIn('本周额度 <b class="o">已用 55%</b>（10-24 重置）', h)
        self.assertNotIn("85%", h)
        self.assertNotIn("$", h)
        self.assertNotIn("st", h.split('"')[1].split())

    def test_line_stale_marks_grey(self):
        now = time.time()
        self.cache({"sevenDay": 6}, ts=now - 45 * 60 - 5)
        h = u.line(now)
        self.assertIn('class="usg st"', h)
        self.assertIn("45 分钟前", h)
        self.assertNotIn("花费", h)


if __name__ == "__main__":
    unittest.main()
