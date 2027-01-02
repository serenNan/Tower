"""外网连接插件（remote_link）安全与开关测试：
核心守住公网拦人逻辑；插件关掉或删掉后，带外网特征的请求一律拒绝（即使带有效令牌），同一 Wi-Fi 本地互联照常。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_file import FeatureFile  # noqa: E402
from test_mirror_server import Base, srv  # noqa: E402

from tower_app.features.web.core import mirror_plugins as plugins, mirror_remote, mirror_tunnel_auth as auth  # noqa: E402


class RemoteLinkSecurityTests(Base, FeatureFile):
    def setUp(self):
        FeatureFile.setUp(self)
        Base.setUp(self)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tok_file = self.tmp / "tunnel-token"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TUNNEL_TOKEN_FILE": str(self.tok_file)}))
        self.token = auth.rotate()
        auth.reset_limits()

    def _public_headers(self, kind="cf", with_token=True):
        h = {}
        if kind == "cf":
            h["Cf-Ray"] = "abc123"
            h["Cf-Connecting-Ip"] = "203.0.113.10"
        elif kind == "funnel":
            h["Tailscale-Funnel-Request"] = "1"
        elif kind == "host":
            h["Host"] = "demo-site.trycloudflare.com"
        if with_token:
            h["Authorization"] = f"Bearer {self.token}"
            h["Cookie"] = f"{auth.COOKIE}={self.token}"
        return h

    def test_default_on_status_and_public_gate(self):
        code, body, _ = self.req("GET", "/remote-link/status")
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertIn("online", data)
        self.assertIn("mode", data)
        # 开着：无令牌拒、有效令牌放
        self.assertFalse(auth.gate(self._public_headers("cf", with_token=False)))
        self.assertTrue(auth.gate(self._public_headers("cf", with_token=True)))
        self.assertTrue(auth.enter(self._public_headers("cf", with_token=False), self.token))

    def test_off_rejects_all_public_requests_even_with_valid_token(self):
        self.set('{"remote_link": false}')
        self.assertEqual(self.req("GET", "/remote-link/status")[0], 404)
        for kind in ("cf", "funnel", "host"):
            with self.subTest(kind=kind):
                hdr = self._public_headers(kind, with_token=True)
                self.assertFalse(auth.gate(hdr), f"插件关掉时 {kind} 外网请求必须拒绝")
                self.assertFalse(auth.enter(hdr, self.token), f"插件关掉时 {kind} 登录入口必须拒绝")
        # 真 HTTP 请求带外网头 + 有效令牌 -> 404
        code, _, _ = self.req("GET", "/s", **{"Cf-Ray": "r1", "Cf-Connecting-Ip": "203.0.113.9", "Authorization": f"Bearer {self.token}"})
        self.assertEqual(code, 404)
        # 同一 Wi-Fi / 本地请求照常放行
        self.assertTrue(auth.gate({"Host": "127.0.0.1:8792"}))
        self.assertEqual(self.req("GET", "/s")[0], 200)
        self.assertIn("/focus", mirror_remote.PATHS)

    def test_off_also_closes_doors_that_skip_the_token(self):
        away = {"Cf-Ray": "r1", "Cf-Connecting-Ip": "203.0.113.9"}
        with mock.patch.object(srv.Handler, "_open", return_value=False) as watch, \
                mock.patch.object(srv.Handler, "_public", return_value=False) as share:
            self.req("GET", "/share/demo", **away)
            self.assertEqual((watch.call_count, share.call_count), (1, 1))
            self.set('{"remote_link": false}')
            for method in ("GET", "POST"):
                self.assertEqual(self.req(method, "/share/demo", **away)[0], 404)
            self.assertEqual((watch.call_count, share.call_count), (1, 1))
            self.req("GET", "/share/demo")  # 同一 Wi-Fi 不受影响
            self.assertEqual((watch.call_count, share.call_count), (2, 2))

    def test_login_link_uses_live_tunnel_first_and_share_uses_fixed_domain(self):
        from tower_plugins.remote_link import hooks, mirror_tunnel_watch as watch
        (self.tmp / "tunnel-url").write_text("https://live.trycloudflare.com\n")
        with mock.patch.object(watch, "repo_local", return_value=self.tmp), mock.patch.object(watch, "named_tunnel_url", return_value="https://fixed.example.com/"):
            self.assertEqual(hooks.public_base(), "https://fixed.example.com")
            self.assertEqual(hooks.public_base(True), "https://live.trycloudflare.com")

    def test_switching_off_stops_running_tunnel(self):
        from tower_plugins.remote_link import mirror_tunnel_watch as watch
        on, real = [True], subprocess.Popen
        procs = []

        def fake(cmd, **kw):
            procs.append(real([sys.executable, "-c", "import time; time.sleep(30)"], **kw))
            on[0] = False
            return procs[-1]
        with mock.patch.object(watch, "repo_local", return_value=self.tmp), mock.patch.object(watch.subprocess, "Popen", side_effect=fake), \
                mock.patch.object(watch, "named_tunnel_config", return_value=None), mock.patch.object(watch.signal, "signal"):
            self.assertEqual(watch.run(notify=lambda *_: None, enabled=lambda: on[0], check_every=0.05), 0)
        self.assertEqual(len(procs), 1)
        self.assertIsNotNone(procs[0].poll())

    def test_removed_plugin_still_rejects_all_public_requests(self):
        with mock.patch.object(plugins, "ALL", []):
            for kind in ("cf", "funnel", "host"):
                hdr = self._public_headers(kind, with_token=True)
                self.assertFalse(auth.gate(hdr))
                self.assertFalse(auth.enter(hdr, self.token))
            # 本地请求照常放行
            self.assertTrue(auth.gate({"Host": "127.0.0.1:8792"}))


if __name__ == "__main__":
    unittest.main()
