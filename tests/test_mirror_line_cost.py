"""mirror_line_cost 单测：每条线累计 ccusage 估算价 + 当前组长会话启动时长。
ccusage / subprocess / 文件全 mock 或落临时目录，不真跑 bunx。"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_line_cost as lc  # noqa: E402

U1, U2 = "00000000-0000-4000-8000-000000000201", "00000000-0000-4000-8000-000000000202"
CX = "00000000-0000-7000-8000-000000000203"
ROWS = [
    {"agent": "claude", "period": U1, "totalCost": 10.0},
    {"agent": "claude", "period": U2, "totalCost": 2.5},
    {"agent": "codex", "period": f"rollout-2026-05-30T22-35-07-{CX}", "totalCost": 4.0},
    {"agent": "pi", "period": "00000000-0000-7000-8000-000000000204", "totalCost": 0},
]


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_LINE_COST": str(self.d / "lc.json"), "TOWER_LOG_DIR": str(self.d),
                                       "TOWER_SESSION_USAGE": str(self.d / "su.json")})
        p.start()
        self.addCleanup(p.stop)
        lc.reset()
        self.addCleanup(lc.reset)

    def run_refresh(self, rows=ROWS, code=0, now=1000.0):
        r = mock.Mock(stdout=json.dumps({"session": rows, "totals": {"totalCost": 1}}), stderr="boom", returncode=code)
        with mock.patch("tower_plugins.quota.mirror_line_cost.subprocess.run", return_value=r) as run, \
                mock.patch("pathlib.Path.exists", return_value=True):
            return lc.refresh(now), run

    def test_sum_by_sid_and_codex_tail_uuid(self):
        lc.register("5@t", U1, "claude")
        lc.register("5@t", CX, "codex")
        lc.register("6@t", U2, "claude")
        ok, run = self.run_refresh()
        self.assertTrue(ok)
        cmd = run.call_args[0][0]
        self.assertIn("session", cmd)
        self.assertIn("--json", cmd)
        a, b = lc.info("5@t", now=1001.0), lc.info("6@t", now=1001.0)
        self.assertEqual(a["cost"], 14.0)
        self.assertEqual(b["cost"], 2.5)
        self.assertEqual(a["by_agent"], {"claude": 10.0, "codex": 4.0})

    def test_old_generation_sid_stays_counted(self):
        lc.register("5@t", U1, "claude")
        lc.register("5@t", U2, "claude")  # 换代：新 sid 并进来，旧的不丢
        self.run_refresh()
        self.assertEqual(lc.info("5@t", now=1001.0)["cost"], 12.5)

    def test_pi_is_unpriced(self):
        lc.register("7@t", "01a1c996-c815-76e8-bd3d-c392beb376cd", "pi")
        self.run_refresh()
        i = lc.info("7@t", now=1001.0)
        self.assertEqual(i["unpriced"], ["pi"])
        self.assertEqual(i["cost"], 0.0)

    def test_failure_keeps_previous_and_logs(self):
        lc.register("5@t", U1, "claude")
        self.run_refresh()
        ok, _ = self.run_refresh(code=1, now=2000.0)
        self.assertFalse(ok)
        self.assertEqual(lc.info("5@t", now=2001.0)["cost"], 10.0)
        log = (self.d / "line-cost.log").read_text()
        self.assertIn("ccusage", log)
        self.assertIn("exit=1", log)

    def test_bad_json_not_overwriting(self):
        lc.register("5@t", U1, "claude")
        self.run_refresh()
        r = mock.Mock(stdout="{}", returncode=0)
        with mock.patch("tower_plugins.quota.mirror_line_cost.subprocess.run", return_value=r), \
                mock.patch("pathlib.Path.exists", return_value=True):
            self.assertFalse(lc.refresh(2000.0))
        self.assertEqual(lc.info("5@t", now=2001.0)["cost"], 10.0)

    def test_stale_cost_is_none(self):
        lc.register("5@t", U1, "claude")
        self.run_refresh()
        self.assertIsNone(lc.info("5@t", now=1000.0 + lc.STALE + 1)["cost"])
        self.assertIsNone(lc.info("9@t", now=1001.0)["cost"])  # 从没采到

    def test_persist_and_start_reads_disk(self):
        lc.register("5@t", U1, "claude")
        self.run_refresh()
        self.assertEqual(json.loads((self.d / "lc.json").read_text())["lines"]["5@t"]["cost"], 10.0)
        lc.reset()
        with mock.patch("threading.Thread"):
            lc.start()
        self.assertEqual(lc.info("5@t", now=1001.0)["cost"], 10.0)
        lc.register("5@t", U2, "claude")  # 读盘后的 sid 集合是并集
        self.assertEqual(set(lc._lines["5@t"]["sids"]), {U1, U2})

    def test_refresh_in_fresh_process_keeps_disk_registry(self):
        """命令行/测试里单独跑 refresh：内存没有看板登记，也不能把盘上的登记表写空。"""
        lc.register("5@t", U1, "claude")
        self.run_refresh(now=1000.0)
        lc.reset()                      # 模拟另一个进程：内存全空、没调 start
        self.run_refresh(now=1100.0)
        j = json.loads((self.d / "lc.json").read_text())
        self.assertEqual(set(j["lines"]), {"5@t"})
        self.assertEqual(j["lines"]["5@t"]["cost"], 10.0)

    def test_prune_long_unseen_lines(self):
        lc.register("5@t", U1, "claude", now=1000.0)
        self.run_refresh(now=1000.0 + lc.KEEP + 10)
        self.assertNotIn("5@t", lc._lines)

    def test_over_lists_old_live_sessions(self):
        lc.register("5@t", U1, "claude", now=5000.0)
        lc.note("5@t", 5000.0 - 30 * 3600, "#5 旧线")
        lc.register("6@t", U2, "claude", now=5000.0)
        lc.note("6@t", 5000.0 - 3 * 3600, "#6 新线")
        self.run_refresh(now=5000.0)
        rows = lc.over(24, now=5100.0)
        self.assertEqual([(r[0], int(r[1] // 3600), r[2]) for r in rows], [("#5 旧线", 30, 10.0)])
        self.assertEqual(lc.over(24, now=5000.0 + 7200), [])  # 超过 1 小时没在看板出现：线可能已关，不再算

    def test_first_wait_skips_fresh_cache(self):
        self.assertEqual(lc._first_wait(5000.0), lc.FIRST_DELAY)  # 从没采过：只等 30 秒
        lc.register("5@t", U1, "claude")
        self.run_refresh(now=5000.0)
        self.assertEqual(lc._first_wait(5000.0 + 100), lc.EVERY - 100)  # 缓存新鲜：等到满一轮
        self.assertEqual(lc._first_wait(5000.0 + lc.EVERY + 50), lc.FIRST_DELAY)  # 已过期：照旧 30 秒

    def test_session_start_per_runtime(self):
        d = self.d
        cl, cx, pi = d / "c.jsonl", d / "x.jsonl", d / "p.jsonl"
        cl.write_text('{"type":"custom-title"}\n{"type":"system","timestamp":"2026-11-19T11:52:01.204Z"}\n')
        cx.write_text('{"timestamp":"2026-11-19T13:18:45.907Z","type":"session_meta","payload":{"timestamp":"2026-11-19T13:17:30.329Z"}}\n')
        pi.write_text('{"type":"session","timestamp":"2026-11-20T05:52:13.235Z"}\n')
        self.assertEqual(lc.session_start(str(cl)), 1795089121.204)
        self.assertEqual(lc.session_start(str(cx)), 1795094250.329)
        self.assertEqual(lc.session_start(str(pi)), 1795153933.235)
        self.assertIsNone(lc.session_start(str(d / "none.jsonl")))
        self.assertIsNone(lc.session_start("opencode:ses_x"))
        self.assertIsNone(lc.session_start(None))


if __name__ == "__main__":
    unittest.main()
