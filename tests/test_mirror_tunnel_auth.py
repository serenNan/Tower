"""mirror_tunnel_auth：公网隧道请求判定、令牌生成/校验/换令牌、失败限流。令牌文件一律指到临时目录。"""
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import tower_app.features.web.core.mirror_tunnel_auth as A


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name) / "tunnel-token"
        p = mock.patch.dict(os.environ, {"TOWER_TUNNEL_TOKEN_FILE": str(self.f)})
        p.start()
        self.addCleanup(p.stop)
        A.reset_limits()


class TestToken(Base):
    def test_ensure_creates_600_and_long(self):
        tok = A.ensure_token()
        self.assertGreaterEqual(len(tok), 43)  # token_urlsafe(32)
        self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o600)
        self.assertEqual(A.ensure_token(), tok)  # 已有不覆盖

    def test_verify_constant_time_and_empty_fails_closed(self):
        tok = A.ensure_token()
        with mock.patch.object(A.hmac, "compare_digest", wraps=A.hmac.compare_digest) as m:
            self.assertTrue(A.verify(tok))
            self.assertFalse(A.verify(tok + "x"))
            self.assertTrue(m.called)
        self.assertFalse(A.verify(""))
        self.f.write_text("")
        self.assertFalse(A.verify(""))  # 空令牌文件：谁也进不来

    def test_missing_file_rejects(self):
        self.assertFalse(A.verify("anything"))

    def test_rotate_invalidates_old(self):
        old = A.ensure_token()
        new = A.rotate()
        self.assertNotEqual(old, new)
        self.assertFalse(A.verify(old))
        self.assertTrue(A.verify(new))
        self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o600)


class TestPublicRequest(unittest.TestCase):
    def test_trycloudflare_host(self):
        for h in ("abc-def.trycloudflare.com", "ABC.trycloudflare.com:443", "a1.trycloudflare.com",
                  "mac.example.ts.net", "Mac.Tail1a2b3c.ts.net:443"):
            self.assertTrue(A.is_public_request({"Host": h}), h)

    def test_lookalike_hosts_not_public(self):
        for h in ("x.trycloudflare.com.evil.com", "evil.com", "trycloudflare.com",
                  "192.168.1.2:8792", "127.0.0.1:8792", "mac.example.ts.net:8792",
                  "mac.example.ts.net.evil.com", ""):
            self.assertFalse(A.is_public_request({"Host": h}), h)

    def test_cf_headers_force_public_even_with_internal_host(self):
        for host in ("192.168.1.2:8792", "127.0.0.1:8792", "localhost:8792"):
            self.assertTrue(A.is_public_request({"Host": host, "Cf-Ray": "8a-HKG"}), host)
            self.assertTrue(A.is_public_request({"Host": host, "Cf-Connecting-Ip": "1.2.3.4"}), host)
            self.assertTrue(A.is_public_request({"Host": host, "Tailscale-Funnel-Request": "?1"}), host)

    def test_header_names_case_insensitive(self):
        self.assertTrue(A.is_public_request({"host": "127.0.0.1:8792", "cf-ray": "x"}))
        self.assertTrue(A.is_public_request({"HOST": "127.0.0.1:8792", "CF-CONNECTING-IP": "x"}))

    def test_empty_cf_header_value_still_counts(self):
        self.assertTrue(A.is_public_request({"Host": "127.0.0.1:8792", "Cf-Ray": ""}))


class TestGate(Base):
    def setUp(self):
        super().setUp()
        self.tok = A.ensure_token()
        self.pub = {"Host": "a.trycloudflare.com", "Cf-Connecting-Ip": "9.9.9.9"}

    def test_non_public_passes_without_token(self):
        self.assertTrue(A.gate({"Host": "192.168.1.2:8792"}))

    def test_public_needs_token(self):
        self.assertFalse(A.gate(self.pub))
        self.assertFalse(A.gate({**self.pub, "Cookie": "tower_t=wrong"}))
        self.assertTrue(A.gate({**self.pub, "Cookie": f"a=1; tower_t={self.tok}; b=2"}))
        self.assertTrue(A.gate({**self.pub, "Authorization": f"Bearer {self.tok}"}))

    def test_internal_host_with_cf_ray_still_needs_token(self):
        h = {"Host": "127.0.0.1:8792", "Cf-Ray": "x"}
        self.assertFalse(A.gate(h))
        self.assertTrue(A.gate({**h, "Cookie": f"tower_t={self.tok}"}))

    def test_lockout_after_five_failures_even_valid_token(self):
        bad = {**self.pub, "Cookie": "tower_t=wrong"}
        for i in range(5):
            self.assertFalse(A.gate(bad, now=100 + i))
        good = {**self.pub, "Cookie": f"tower_t={self.tok}"}
        self.assertFalse(A.gate(good, now=110))
        self.assertFalse(A.gate(good, now=163))
        self.assertTrue(A.gate(good, now=170))  # 第 5 次失败在 104，锁到 164 之后

    def test_missing_token_burst_rejected_without_locking_ip(self):
        # 模拟手机切回前台丢 Cookie 后并发发出大量无令牌请求：一律拒绝(404)，但不锁 IP，带正确 Bearer 的探活立刻放行
        for i in range(20):
            self.assertFalse(A.gate(self.pub, now=100 + i * 0.001))
        self.assertTrue(A.gate({**self.pub, "Authorization": f"Bearer {self.tok}"}, now=101))
        self.assertTrue(A.gate({**self.pub, "Cookie": f"tower_t={self.tok}"}, now=101))

    def test_failures_outside_window_dont_lock(self):
        bad = {**self.pub, "Cookie": "tower_t=wrong"}
        for i in range(4):
            A.gate(bad, now=100 + i)
        A.gate(bad, now=200)  # 窗口外，只算 1 次
        good = {**self.pub, "Cookie": f"tower_t={self.tok}"}
        self.assertTrue(A.gate(good, now=201))

    def test_other_ip_not_locked(self):
        bad = {**self.pub, "Cookie": "tower_t=wrong"}
        for i in range(5):
            A.gate(bad, now=100 + i)
        other = {"Host": "a.trycloudflare.com", "Cf-Connecting-Ip": "8.8.8.8", "Cookie": f"tower_t={self.tok}"}
        self.assertTrue(A.gate(other, now=105))

    def test_missing_ip_uses_global_bucket(self):
        h = {"Host": "a.trycloudflare.com"}
        bad = {**h, "Cookie": "tower_t=wrong"}
        for i in range(5):
            A.gate(bad, now=100 + i)
        self.assertFalse(A.gate({**h, "Cookie": f"tower_t={self.tok}"}, now=105))

    def test_funnel_request_requires_token_and_rate_limits_by_xff(self):
        # 反向代理在 XFF 末尾追加真实 IP，取末段防客户端伪造前缀绕过限流
        h = {"Host": "mac.example.ts.net", "Tailscale-Funnel-Request": "?1", "X-Forwarded-For": "1.1.1.1, 203.0.113.5"}
        self.assertFalse(A.gate(h, now=100))
        self.assertTrue(A.gate({**h, "Authorization": f"Bearer {self.tok}"}, now=101))
        for i in range(5):
            spoofed = {**h, "X-Forwarded-For": f"9.9.9.{i}, 203.0.113.5", "Authorization": "Bearer wrong"}
            self.assertFalse(A.gate(spoofed, now=102 + i))
        # 第 5 次带错令牌失败后该末尾真实 IP 被锁（哪怕再伪造前缀），其他真实 IP 不受影响
        self.assertFalse(A.gate({**h, "X-Forwarded-For": "8.8.8.8, 203.0.113.5", "Authorization": f"Bearer {self.tok}"}, now=110))
        other = {**h, "X-Forwarded-For": "198.51.100.9", "Authorization": f"Bearer {self.tok}"}
        self.assertTrue(A.gate(other, now=110))

    def test_custom_public_host_requires_token_even_without_cf_headers(self):
        with mock.patch.dict(os.environ, {"TOWER_PUBLIC_HOSTS": "tower.example.xyz"}):
            self.assertTrue(A.is_public_request({"Host": "tower.example.xyz"}))
            self.assertFalse(A.gate({"Host": "tower.example.xyz"}, now=200))
            self.assertTrue(A.gate({"Host": "tower.example.xyz", "Authorization": f"Bearer {self.tok}"}, now=201))
            self.assertFalse(A.is_public_request({"Host": "tower.example.xyz:8792"}))

    def test_bucket_dict_capped(self):
        for i in range(A.MAX_KEYS + 50):
            A.gate({"Host": "a.trycloudflare.com", "Cf-Connecting-Ip": f"10.0.{i // 250}.{i % 250}", "Cookie": "tower_t=wrong"}, now=100)
        self.assertLessEqual(A.tracked(), A.MAX_KEYS)


class TestGitignore(unittest.TestCase):
    def test_token_url_log_files_are_gitignored(self):
        import subprocess
        repo = Path(__file__).resolve().parents[1]
        for n in ("tunnel-token", "tunnel-url", "cloudflared.log"):
            r = subprocess.run(["git", "check-ignore", "-q", f".local/{n}"], cwd=repo)
            self.assertEqual(r.returncode, 0, n)


class TestCli(Base):
    def test_init_rotate_cli_do_not_print_token(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            A.main(["init"])
            tok1 = self.f.read_text().strip()
            A.main(["rotate"])
        tok2 = self.f.read_text().strip()
        self.assertNotEqual(tok1, tok2)
        self.assertNotIn(tok1, buf.getvalue())
        self.assertNotIn(tok2, buf.getvalue())


class TestSafeNext(unittest.TestCase):
    def test_only_local_relative_paths(self):
        for ok in ("/", "/s", "/s/w3J:p1", "/docs?a=1"):
            self.assertEqual(A.safe_next(ok), ok)
        for bad in ("//evil.com", "https://evil.com", "/\\evil.com", "evil.com", "", None,
                    "/a\r\nSet-Cookie: x", "/a\nb", "/a\\b", "/\t/evil.com", "/\x00/x", "/\x7f", "/中文"):
            self.assertEqual(A.safe_next(bad), "/", repr(bad))


class TestEnter(Base):
    PUB = {"Host": "x.trycloudflare.com", "Cf-Connecting-Ip": "9.9.9.9"}

    def test_valid_token_true_wrong_or_empty_false(self):
        tok = A.ensure_token()
        self.assertTrue(A.enter(self.PUB, tok))
        self.assertFalse(A.enter(self.PUB, "nope"))
        self.assertFalse(A.enter(self.PUB, ""))
        self.assertFalse(A.enter(self.PUB, None))

    def test_five_wrong_locks_ip_then_real_token_rejected(self):
        tok = A.ensure_token()
        for i in range(5):
            self.assertFalse(A.enter(self.PUB, "bad%d" % i), i)
        self.assertFalse(A.enter(self.PUB, tok))  # 已锁
        self.assertFalse(A.gate({**self.PUB, "Cookie": "tower_t=" + tok}))  # 与 gate 共用锁
        self.assertTrue(A.enter({**self.PUB, "Cf-Connecting-Ip": "1.1.1.1"}, tok))  # 别的 IP 不受影响

    def test_lock_shared_with_gate_failures(self):
        tok = A.ensure_token()
        for _ in range(5):
            A.gate({**self.PUB, "Cookie": "tower_t=bad"})
        self.assertFalse(A.enter(self.PUB, tok))

    def test_lock_expires(self):
        tok = A.ensure_token()
        for i in range(5):
            A.enter(self.PUB, "bad%d" % i)
        with mock.patch.object(A.time, "time", return_value=time.time() + A.LOCK + 1):
            self.assertTrue(A.enter(self.PUB, tok))

    def test_x_forwarded_for_used_when_no_cf_ip(self):
        tok = A.ensure_token()
        h = {"Host": "x.trycloudflare.com", "X-Forwarded-For": "7.7.7.7"}
        for i in range(5):
            A.enter(h, "bad%d" % i)
        self.assertFalse(A.enter(h, tok))


class TestSetCookie(unittest.TestCase):
    def test_header(self):
        self.assertEqual(A.set_cookie_header("tok", False), "tower_t=tok; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax")
        self.assertEqual(A.set_cookie_header("tok", True), "tower_t=tok; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax; Secure")


class TestLinkCli(Base):
    def run_cli(self, argv):
        import io, contextlib
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = A.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def local(self, url=None):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        loc = Path(t.name)
        if url is not None:
            (loc / "tunnel-url").write_text(url + "\n")
        p = mock.patch("tower_plugins.remote_link.mirror_tunnel_watch.repo_local", return_value=loc)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"TOWER_PUBLIC_HOSTS": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_link_prints_full_url(self):
        tok = A.ensure_token()
        self.local("https://tower.example.com")
        rc, out, err = self.run_cli(["link"])
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.strip(), "https://tower.example.com/_t/enter?t=" + quote(tok, safe=""))

    def test_link_next_appended_only_when_valid_and_not_root(self):
        tok = A.ensure_token()
        self.local("https://tower.example.com/")
        base = "https://tower.example.com/_t/enter?t=" + quote(tok, safe="")
        rc, out, _ = self.run_cli(["link", "--next", "/s/w3J:p1"])
        self.assertEqual(out.strip(), base + "&next=" + quote("/s/w3J:p1", safe=""))
        for n in ("/", "//evil.com", "https://evil.com"):
            self.assertEqual(self.run_cli(["link", "--next", n])[1].strip(), base, n)

    def test_link_falls_back_to_named_tunnel_url(self):
        tok = A.ensure_token()
        self.local()
        with mock.patch.dict(os.environ, {"TOWER_PUBLIC_HOSTS": "named.example.com"}):
            rc, out, _ = self.run_cli(["link"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("https://named.example.com/_t/enter?t=" + quote(tok, safe="")))

    def test_link_missing_url_or_token_errors_to_stderr(self):
        A.ensure_token()
        self.local()
        rc, out, err = self.run_cli(["link"])
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("地址", err)
        self.local("https://tower.example.com")
        self.f.write_text("")
        rc, out, err = self.run_cli(["link"])
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("令牌", err)
        self.f.unlink()
        self.assertEqual(self.run_cli(["link"])[0], 1)

    def test_link_error_does_not_leak_token(self):
        tok = A.ensure_token()
        self.local()
        self.assertNotIn(tok, self.run_cli(["link"])[2])


if __name__ == "__main__":
    unittest.main()
