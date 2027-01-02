"""Host 白名单：IP、<LocalHostName>.local（Bonjour）、MagicDNS 名；取不到的名字跳过；服务端据此放行 / 拒绝。"""
import http.client, unittest
from unittest import mock

from tests import test_mirror_server as T
import tower_app.features.web.core.mirror_hosts as mirror_hosts
import mirror_server as srv


class TestAllowed(unittest.TestCase):
    def test_all_names_lowercased_with_port(self):
        self.assertEqual(mirror_hosts.allowed(["192.168.1.30"], 8792, "Test-Mac", "Mac.Tail1.ts.net"),
                         {"192.168.1.30:8792", "test-mac.local:8792", "mac.tail1.ts.net:8792"})

    def test_missing_names_skipped(self):
        self.assertEqual(mirror_hosts.allowed(["10.0.0.2"], 8792, "", ""), {"10.0.0.2:8792"})
        self.assertEqual(mirror_hosts.allowed(["10.0.0.2"], 8792, "  \n", ""), {"10.0.0.2:8792"})
        self.assertEqual(mirror_hosts.allowed(["127.0.0.1"], 8792), {"127.0.0.1:8792", "localhost:8792"})  # 本机 Chrome 应用窗口


class TestPublicWildcard(unittest.TestCase):
    def test_trycloudflare_wildcard_ok_any_random_name(self):
        hosts = mirror_hosts.allowed(["192.168.1.30"], 8792)
        for h in ("abc-def.trycloudflare.com", "Xy-1.trycloudflare.com:443",
                  "mac.example.ts.net", "Mac.Tail1a2b3c.ts.net:443"):
            self.assertTrue(mirror_hosts.host_ok(h, hosts), h)

    def test_lookalikes_and_unknown_rejected(self):
        hosts = mirror_hosts.allowed(["192.168.1.30"], 8792)
        for h in ("x.trycloudflare.com.evil.com", "evil.com", "trycloudflare.com", "",
                  "a.b.trycloudflare.com", "mac.tail1.ts.net:8792", "x.ts.net", "a.b.c.ts.net",
                  "mac.tail1.ts.net.evil.com"):
            self.assertFalse(mirror_hosts.host_ok(h, hosts), h)
        self.assertTrue(mirror_hosts.host_ok("192.168.1.30:8792", hosts))

    def test_origin_https_only_for_public_host(self):
        hosts = {"127.0.0.1:8792"}
        self.assertTrue(mirror_hosts.origin_ok("https://a.trycloudflare.com", "a.trycloudflare.com", hosts))
        self.assertTrue(mirror_hosts.origin_ok("https://mac.tail1.ts.net", "mac.tail1.ts.net", hosts))
        self.assertFalse(mirror_hosts.origin_ok("http://mac.tail1.ts.net", "mac.tail1.ts.net", hosts))
        self.assertFalse(mirror_hosts.origin_ok("http://a.trycloudflare.com", "a.trycloudflare.com", hosts))
        self.assertFalse(mirror_hosts.origin_ok("https://127.0.0.1:8792", "127.0.0.1:8792", hosts))
        self.assertTrue(mirror_hosts.origin_ok("http://127.0.0.1:8792", "127.0.0.1:8792", hosts))
        self.assertFalse(mirror_hosts.origin_ok("https://b.trycloudflare.com", "a.trycloudflare.com", hosts))

    def test_custom_public_hosts_from_env(self):
        import os
        hosts = {"127.0.0.1:8792"}
        with mock.patch.dict(os.environ, {"TOWER_PUBLIC_HOSTS": "tower.example.xyz, alt.example.org"}):
            self.assertTrue(mirror_hosts.host_ok("tower.example.xyz", hosts))
            self.assertTrue(mirror_hosts.host_ok("TOWER.EXAMPLE.XYZ:443", hosts))
            self.assertFalse(mirror_hosts.host_ok("tower.example.xyz:8792", hosts))
            self.assertTrue(mirror_hosts.origin_ok("https://tower.example.xyz", "tower.example.xyz", hosts))
            self.assertFalse(mirror_hosts.origin_ok("http://tower.example.xyz", "tower.example.xyz", hosts))
            self.assertFalse(mirror_hosts.host_ok("other.example.xyz", hosts))


class TestServerAcceptsLocalName(T.Base):
    NAME = "Test-Mac.local"

    def setUp(self):
        super().setUp()
        self.port = self.host.split(":")[1]
        self.s.hosts = mirror_hosts.allowed(["127.0.0.1"], self.port, "Test-Mac")

    def req_as(self, host, method="GET", path="/docs", **hdr):
        c = http.client.HTTPConnection("127.0.0.1", int(self.port), timeout=5)
        c.putrequest(method, path, skip_host=True)
        for k, v in {"Host": host, **hdr}.items():
            c.putheader(k, v)
        c.endheaders()
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_get_via_local_name_any_case(self):
        self.assertEqual(self.req_as(f"{self.NAME}:{self.port}"), 200)
        self.assertEqual(self.req_as(f"{self.NAME.lower()}:{self.port}"), 200)

    def test_other_names_rejected(self):
        self.assertEqual(self.req_as(f"evil.local:{self.port}"), 404)
        self.assertEqual(self.req_as(f"{self.NAME}:9999"), 404)

    def test_post_origin_must_match_local_name(self):
        tok = srv.csrf(T.KEY)
        h = f"{self.NAME}:{self.port}"
        ok = self.req_as(h, "POST", "/s/w9%3Ap9/stop", Origin="http://" + h, **{"X-Board-Token": tok, "Content-Length": "0"})
        self.assertEqual(ok, 404)  # 过了 Host/Origin/CSRF，只是会话不存在
        bad = self.req_as(h, "POST", "/s/w9%3Ap9/stop", Origin="http://evil.local", **{"X-Board-Token": tok, "Content-Length": "0"})
        self.assertEqual(bad, 403)


if __name__ == "__main__":
    unittest.main()
