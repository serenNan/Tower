"""mirror_server 公网隧道鉴权接入：公网请求（Cf-Ray/Cf-Connecting-Ip 头或 trycloudflare Host）无/错令牌一律 404，
非公网行为不变；Origin 认 https；/task/site 代理不把令牌 cookie 转给上游。处理函数全 mock。"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_mirror_server import srv
import tower_app.features.web.core.mirror_tunnel_auth as A
from tests.feature_file import needs, plugin
_tasksite = plugin('task_center', 'tasksite')

PUB = "abc-def.trycloudflare.com"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p = mock.patch.dict(os.environ, {"TOWER_TUNNEL_TOKEN_FILE": str(Path(t.name) / "tok")})
        p.start()
        self.addCleanup(p.stop)
        A.reset_limits()
        self.tok = A.ensure_token()

    def get(self, headers, path="/s"):
        h = object.__new__(srv.Handler)
        h.command, h.path, h.headers = "GET", path, headers
        h.server = SimpleNamespace(hosts={"127.0.0.1:8792"})
        h.client_address = ("127.0.0.1", 1)
        h.reply = mock.Mock()
        with mock.patch.object(srv, "read_key", return_value="k"), mock.patch.object(h, "route") as r:
            h.do_GET()
        return h, r

    def post(self, headers, path="/open", body=None):
        raw = json.dumps(body or {"pane": "w1:p1"}).encode()
        h = object.__new__(srv.Handler)
        h.command, h.path = "POST", path
        h.headers = {"Content-Length": str(len(raw)), **headers}
        h.server = SimpleNamespace(hosts={"127.0.0.1:8792"})
        h.client_address = ("127.0.0.1", 1)
        h.rfile = io.BytesIO(raw)
        h.reply = mock.Mock()
        with mock.patch.object(srv, "read_key", return_value="k"), \
                mock.patch.object(srv.remote, "forward", return_value=(200, "ok")), \
                (mock.patch.object(_tasksite, "fetch", return_value=(200, b"{}", "application/json", [])) if _tasksite else contextlib.nullcontext()) as f:
            h.do_POST()
        return h, f

class TestEnter(Base):
    def enter(self, query, headers=None, method="GET", path_="/_t/enter"):
        h = object.__new__(srv.Handler)
        h.command, h.path = method, path_ + (("?" + query) if query else "")
        h.headers = {"Host": PUB, **(headers or {})}
        h.server = SimpleNamespace(hosts={"127.0.0.1:8792"})
        h.client_address = ("127.0.0.1", 1)
        h.reply = mock.Mock()
        with mock.patch.object(srv, "read_key", return_value="k"), mock.patch.object(h, "route") as r:
            h.do_GET()
        return h, r

    def ok(self, query, **kw):
        h, r = self.enter(query, **kw)
        r.assert_not_called()
        a = h.reply.call_args
        self.assertEqual(a.args[0], 302)
        return dict(a.kwargs["extra"])

    def test_valid_token_302_with_cookie_and_location(self):
        ex = self.ok("t=" + self.tok)
        self.assertEqual(ex["Location"], "/")
        self.assertEqual(ex["Set-Cookie"], f"tower_t={self.tok}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax; Secure")
        self.assertEqual(ex["Cache-Control"], "no-store")
        self.assertEqual(ex["Referrer-Policy"], "no-referrer")

    def test_cookie_then_public_home_allowed(self):
        cookie = self.ok("t=" + self.tok)["Set-Cookie"].split(";")[0]
        h, r = self.get({"Host": PUB, "Cookie": cookie}, "/")
        r.assert_called_once()

    def test_non_public_request_has_no_secure(self):
        ex = self.ok("t=" + self.tok, headers={"Host": "127.0.0.1:8792"})
        self.assertNotIn("Secure", ex["Set-Cookie"])

    def test_next_valid_and_evil(self):
        self.assertEqual(self.ok(f"t={self.tok}&next=/s/w3J:p1")["Location"], "/s/w3J:p1")
        from urllib.parse import quote
        for n in ("//evil.com", "https://evil.com", "/\\evil.com"):
            self.assertEqual(self.ok(f"t={self.tok}&next={quote(n, safe='')}")["Location"], "/", n)

    def test_missing_or_wrong_t_404(self):
        for q in ("", "next=/s", "t=", "t=wrong"):
            h, r = self.enter(q)
            self.assertEqual(h.reply.call_args.args[:2], (404, "not found"), q)
            r.assert_not_called()
            self.assertNotIn("extra", h.reply.call_args.kwargs)

    def test_five_wrong_locks_then_real_token_404(self):
        for i in range(5):
            self.assertEqual(self.enter("t=bad%d" % i)[0].reply.call_args.args[0], 404)
        h, _ = self.enter("t=" + self.tok)
        self.assertEqual(h.reply.call_args.args[0], 404)

    def test_duplicate_token_param_404(self):
        h, _ = self.enter(f"t={self.tok}&t={self.tok}")
        self.assertEqual(h.reply.call_args.args[0], 404)

    def test_head_does_not_set_cookie(self):
        h, r = self.enter("t=" + self.tok, method="HEAD")
        self.assertEqual(h.reply.call_args.args[0], 404)
        self.assertNotIn("extra", h.reply.call_args.kwargs)

    def test_token_not_in_timing_log(self):
        import tower_app.features.web.core.mirror_timing as timing
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TOWER_MIRROR_TIMING": str(Path(d) / "t.log")}):
            h = object.__new__(srv.Handler)
            h.command, h.path = "GET", f"/_t/enter?t={self.tok}"
            h.headers = {"Host": PUB}
            h.server = SimpleNamespace(hosts={"127.0.0.1:8792"})
            h.client_address = ("127.0.0.1", 1)
            h._t0 = -1e9  # 强制算「慢请求」，保证会写日志
            h.send_response = h.send_header = h.end_headers = mock.Mock()
            h.wfile = io.BytesIO()
            srv.Handler.reply(h, 302, "", extra=[("Location", "/")])
            logged = (Path(d) / "t.log").read_text()
        self.assertIn("/_t/enter", logged)
        self.assertNotIn(self.tok, logged)
        self.assertNotIn("t=", logged)



class TestGetGate(Base):
    def test_public_host_without_token_404_and_not_routed(self):
        h, r = self.get({"Host": PUB})
        self.assertEqual(h.reply.call_args.args[0], 404)
        r.assert_not_called()

    def test_wrong_token_same_404(self):
        h, r = self.get({"Host": PUB, "Cookie": "tower_t=nope"})
        self.assertEqual(h.reply.call_args.args[:2], (404, "not found"))
        r.assert_not_called()

    def test_valid_cookie_on_public_host_routes(self):
        h, r = self.get({"Host": PUB, "Cookie": f"tower_t={self.tok}"})
        r.assert_called_once()

    def test_internal_host_with_cf_ray_needs_token(self):
        for host in ("127.0.0.1:8792", "192.168.1.2:8792"):
            h, r = self.get({"Host": host, "Cf-Ray": "8a-HKG"})
            self.assertEqual(h.reply.call_args.args[0], 404, host)
            r.assert_not_called()
        h, r = self.get({"Host": "127.0.0.1:8792", "Cf-Ray": "x", "Cookie": f"tower_t={self.tok}"})
        r.assert_called_once()

    def test_internal_without_cf_headers_unchanged(self):
        h, r = self.get({"Host": "127.0.0.1:8792"})
        r.assert_called_once()

    def test_unknown_host_still_404(self):
        h, r = self.get({"Host": "evil.com"})
        self.assertEqual(h.reply.call_args.args[0], 404)
        r.assert_not_called()


class TestPostGate(Base):
    def test_public_post_without_token_404(self):
        h, _ = self.post({"Host": PUB, "Origin": "https://" + PUB, "X-Board-Token": srv.csrf("k")})
        self.assertEqual(h.reply.call_args.args[0], 404)

    @needs('task_center')
    def test_tasksite_post_public_needs_token(self):
        h, f = self.post({"Host": PUB, "Origin": "https://" + PUB}, "/task/site/api/x")
        self.assertEqual(h.reply.call_args.args[0], 404)
        f.assert_not_called()

    @needs('task_center')
    def test_tasksite_post_public_with_token_and_https_origin_ok(self):
        h, f = self.post({"Host": PUB, "Origin": "https://" + PUB, "Cookie": f"tower_t={self.tok}"}, "/task/site/api/x")
        self.assertEqual(h.reply.call_args.args[0], 200)
        f.assert_called_once()

    def test_public_post_https_origin_and_csrf_ok(self):
        h, _ = self.post({"Host": PUB, "Origin": "https://" + PUB, "X-Board-Token": srv.csrf("k"),
                          "Cookie": f"tower_t={self.tok}"})
        self.assertEqual(h.reply.call_args.args[0], 200)

    def test_public_post_http_origin_rejected(self):
        h, _ = self.post({"Host": PUB, "Origin": "http://" + PUB, "X-Board-Token": srv.csrf("k"),
                          "Cookie": f"tower_t={self.tok}"})
        self.assertEqual(h.reply.call_args.args[0], 403)

    def test_public_post_other_https_origin_rejected(self):
        h, _ = self.post({"Host": PUB, "Origin": "https://evil.trycloudflare.com", "X-Board-Token": srv.csrf("k"),
                          "Cookie": f"tower_t={self.tok}"})
        self.assertEqual(h.reply.call_args.args[0], 403)

    def test_internal_post_unchanged(self):
        h, _ = self.post({"Host": "127.0.0.1:8792", "Origin": "http://127.0.0.1:8792", "X-Board-Token": srv.csrf("k")})
        self.assertEqual(h.reply.call_args.args[0], 200)
        h, _ = self.post({"Host": "127.0.0.1:8792", "Origin": "https://127.0.0.1:8792", "X-Board-Token": srv.csrf("k")})
        self.assertEqual(h.reply.call_args.args[0], 403)  # https 只给公网 Host

    def test_internal_host_with_cf_ray_post_needs_token(self):
        h, _ = self.post({"Host": "127.0.0.1:8792", "Cf-Ray": "x", "Origin": "http://127.0.0.1:8792", "X-Board-Token": srv.csrf("k")})
        self.assertEqual(h.reply.call_args.args[0], 404)


class TestOtherMethodsGated(Base):
    def test_public_put_without_token_404_not_405(self):
        h = object.__new__(srv.Handler)
        h.command, h.path, h.headers = "PUT", "/", {"Host": PUB}
        h.reply = mock.Mock()
        h._deny()
        self.assertEqual(h.reply.call_args.args[0], 404)


class TestUnknownMethodsGated(Base):
    def call(self, method, headers):
        h = object.__new__(srv.Handler)
        h.command, h.path, h.headers = method, "/", headers
        h.reply = mock.Mock()
        h.send_error = mock.Mock()
        getattr(h, "do_" + method)()
        return h

    def test_public_unknown_methods_404_without_token(self):
        for m in ("TRACE", "CONNECT", "PROPFIND"):
            h = self.call(m, {"Host": PUB})
            self.assertEqual(h.reply.call_args.args[0], 404, m)
            h.send_error.assert_not_called()

    def test_internal_unknown_method_keeps_501(self):
        h = self.call("TRACE", {"Host": "127.0.0.1:8792"})
        h.send_error.assert_called_once()
        self.assertEqual(h.send_error.call_args.args[0], 501)


class TestQueryTokenRejected(Base):
    def test_token_in_query_string_still_404(self):
        for q in (f"/s?token={self.tok}", f"/s?k={self.tok}", f"/s?tower_t={self.tok}"):
            h, r = self.get({"Host": PUB}, q)
            self.assertEqual(h.reply.call_args.args[0], 404, q)
            r.assert_not_called()


if __name__ == "__main__":
    unittest.main()
