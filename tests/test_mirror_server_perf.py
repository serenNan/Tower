"""/perf.json 只读缓存路由和后台采集启动；采集模块全 mock。"""
import json
import unittest
from unittest import mock

from tests.feature_file import needs
from tests.test_mirror_server import Base, srv
from tower_plugins.machine import web as machine_web
from tower_plugins.remote_test import api as offload_api


class TestPerfRoute(Base):
    def setUp(self):
        super().setUp()
        self.perf = self.enterContext(mock.patch.object(machine_web, "mirror_perf"))
        self.data = {"level": "normal", "summary": "压力正常", "updated_at": 1234,
                     "pressure": {"value": 1, "label": "正常"},
                     "swap": {"used": 4, "total": 14, "percent": 29},
                     "load": {"one": 4, "cores": 10}, "memory": {"total": 24, "used": 16, "compressed": 3},
                     "claude": {"count": 31, "memory": 9},
                     "codex": {"count": 5, "idle": 3, "memory": 1}, "top": [],
                     "chronod": {"count": 1, "memory": 1}, "stale": False, "age": 15,
                     "last_error": "", "largest": {"name": "claude", "memory": 9}}
        self.perf.snapshot.return_value = self.data
        self.enterContext(mock.patch.object(offload_api, "offload_view", side_effect=AssertionError("测试不许连 Windows")))

    def test_get_reads_cached_snapshot_only(self):
        with mock.patch.object(srv.subprocess, "run", side_effect=AssertionError("请求不可采集")):
            code, body, response = self.req("GET", "/perf.json")
        self.assertEqual((code, json.loads(body)), (200, self.data))
        self.perf.snapshot.assert_called_once_with()
        self.perf.start.assert_not_called()
        self.assertEqual(response.getheader("Content-Type"), "application/json")
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(response.getheader("Content-Security-Policy"), srv.CSP)
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")

    def test_program_list_only_comes_with_an_open_panel(self):
        plan = {"fix": [], "programs": [1], "by_app": {"QQ": 2}, "totals": None}
        self.perf.snapshot.side_effect = lambda: {**self.data, "plan": plan}  # 真的每次都给一份新的
        self.assertEqual(json.loads(self.req("GET", "/perf.json")[1])["plan"], {"fix": [], "totals": None})
        with mock.patch.object(machine_web.test_budget, "status", return_value={"limit": 2}), \
             mock.patch.object(offload_api, "offload_view", return_value={"state": "off"}):  # 不挡住会真连 Windows
            got = json.loads(self.req("GET", "/perf.json?budget=1")[1])
        self.assertEqual((got["plan"], got["test_budget"], got["offload"]), (plan, {"limit": 2}, {"state": "off"}))

    def test_wrong_host_does_not_read_cache(self):
        self.assertEqual(self.req("GET", "/perf.json", Host="evil.example")[0], 404)
        self.perf.snapshot.assert_not_called()

    def test_missing_key_uses_existing_get_guard(self):
        self.keyf.unlink()
        self.assertEqual(self.req("GET", "/perf.json")[0], 503)
        self.perf.snapshot.assert_not_called()

    def test_get_needs_no_origin_or_csrf_token(self):
        self.assertEqual(self.req("GET", "/perf.json", Origin="http://evil.example",
                                  **{"X-Board-Token": "wrong"})[0], 200)

    def test_head_has_no_body(self):
        code, body, response = self.req("HEAD", "/perf.json")
        self.assertEqual((code, body), (200, ""))
        self.assertGreater(int(response.getheader("Content-Length")), 0)

    def test_post_and_other_mutating_methods_stay_rejected(self):
        self.assertEqual(self.req("POST", "/perf.json")[0], 404)
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            self.assertEqual(self.req(method, "/perf.json")[0], 405, method)
        self.perf.snapshot.assert_not_called()

    def test_old_key_query_is_stripped_before_cache_read(self):
        code, _, response = self.req("GET", "/perf.json?k=old")
        self.assertEqual((code, response.getheader("Location")), (302, "/perf.json"))
        self.perf.snapshot.assert_not_called()


class TestPerfStartup(unittest.TestCase):
    def test_main_starts_background_collector_once(self):
        with mock.patch.object(machine_web.mirror_perf, "start") as start, \
                mock.patch.object(machine_web.mirror_perf, "snapshot") as snap, \
                mock.patch.object(srv.log_rotate, "rotate_all"), \
                mock.patch.object(srv, "bind_servers", return_value=([("127.0.0.1", mock.Mock())], ["127.0.0.1"])), mock.patch.object(srv.threading, "Thread"), \
                mock.patch.object(srv, "_run", return_value="tower"), mock.patch.object(srv, "watchdog"), \
                mock.patch.object(srv.stuck_notify, "start"), mock.patch.object(srv.idle_sweep, "start"), mock.patch.object(srv.heavy_guard, "start"), mock.patch.object(srv.mirror_model_catalog, "start"), \
                mock.patch.object(srv.status_refresh, "start") as refresh:
            srv.main(["--bind", "127.0.0.1", "--port", "18792"])
        start.assert_called_once_with()
        refresh.assert_called_once_with()
        snap.assert_not_called()


class TestFourPluginsGetRoutes(Base):
    """经插件路由真实请求四个插件的全部 GET 地址，确认状态码与搬家前一致。"""

    @needs('radar')
    def test_all_four_plugins_get_routes(self):
        import os
        from tower_plugins.command import roster as command_roster
        from tower_plugins.machine import mirror_perf_history as perf_history
        from tower_plugins.radar import report as radar_report
        with mock.patch.object(machine_web, "mirror_perf") as perf, \
                mock.patch.object(perf_history, "series", return_value={"points": []}), \
                mock.patch.object(radar_report, "content", return_value="<html><body>报告</body></html>"), \
                mock.patch.object(command_roster, "rows", return_value=[]), \
                mock.patch.dict(os.environ, {"TOWER_COMMAND_DIR": str(self.tmp / "command")}):
            perf.snapshot.return_value = {"level": "normal", "updated_at": 1}
            self.assertEqual(self.req("GET", "/perf.json")[0], 200)
            code, body, _ = self.req("GET", "/perf/history.json?range=1h")
            self.assertEqual((code, json.loads(body)), (200, {"points": []}))
            self.assertEqual(self.req("GET", "/radar")[0], 200)
            self.assertEqual(self.req("GET", "/radar/report")[0], 200)
            self.assertEqual(self.req("GET", "/radar/report", **{"Sec-Fetch-Dest": "document"})[0], 403)
            self.assertEqual(self.req("GET", "/command")[0], 200)
            self.assertEqual(self.req("GET", "/command/m")[0], 200)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TOWER_PREVIEW", None)
                self.assertEqual(self.req("GET", "/pomo-preview")[0], 404)
                self.assertEqual(self.req("GET", "/pomo-preview/frame")[0], 404)
            with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}, clear=False):
                self.assertEqual(self.req("GET", "/pomo-preview")[0], 200)
                self.assertEqual(self.req("GET", "/pomo-preview/frame")[0], 200)


if __name__ == "__main__":
    unittest.main()
