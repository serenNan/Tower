"""mirror_server 单测：真起 127.0.0.1 随机端口，subprocess 全 mock。"""
import http.client
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from tests.feature_file import has
from pathlib import Path
from unittest import mock
from tests.test_mirror_wait_clock import Clock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
_spec = importlib.util.spec_from_file_location("mirror_server", SD / "mirror_server.py")
srv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(srv)

KEY = "s3cret-key"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        d = self.tmp
        for sub in ("tower", "kehu/sub"):
            (d / sub).mkdir(parents=True)
        (d / "tower" / "#8 x.html").write_text("<p>old</p>")
        (d / "tower" / "#8 y.html").write_text("<p>new</p>")
        os.utime(d / "tower" / "#8 x.html", (1000, 1000))
        (d / "tower" / "a.png").write_bytes(b"\x89PNG")
        for n in ("_brief.md", "a.md", "x.json", ".hidden.html"):
            (d / "tower" / n).write_text("x")
        (d / "kehu" / "sub" / "q.html").write_text("<p>q</p>")
        (d / "secret.html").write_text("secret")
        os.symlink(d / "secret.html", d / "tower" / "link.html")
        self.keyf = d / "key"
        self.keyf.write_text(KEY)
        env = {"TOWER_MIRROR_KEY_FILE": str(self.keyf),
               "TOWER_MIRROR_ROOTS": json.dumps({"tower": str(d / "tower"), "kehu": str(d / "kehu"),
                                                 "gone": str(d / "nope")}),
               "TOWER_TASKS_FILE": str(d / "no-tasks.json"), "TOWER_SESSION_META_FILE": str(d / "session-meta.json"),
               "TOWER_BOARD_STATUS_DIR": str(d / "no-status"),
               "TOWER_MIRROR_PINS": str(d / "pins.json"), "TOWER_USAGE_CACHE": str(d / "quota.json"),
               "TOWER_MIRROR_TIMING": str(d / "timing.log"), "TOWER_DOCS_SEEN": str(d / "seen.json"), "TOWER_DOCS_VERSIONS": str(d / "versions"), "TOWER_ISSUES_DIR": str(d / "issues"),
               "TOWER_COMPANIES_FILE": str(d / "companies.md"), "TOWER_COMPANIES_DIR": str(d / "companies")}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(srv.sess, "_SESSION_CACHE", None),
                  mock.patch.object(srv.sess.pb, "_herdr", lambda *a: None),
                  mock.patch.object(srv.sess.appr, "read_screen", return_value=None)):  # herdr 不可用
            p.start()
            self.addCleanup(p.stop)
        self.s = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.host = f"127.0.0.1:{self.s.server_address[1]}"
        self.s.hosts = {self.host}
        threading.Thread(target=self.s.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()  # 默认 0.5s 轮询，shutdown 要多等半拍
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def req(self, method, path, **hdr):
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request(method, path, headers=hdr)
        r = c.getresponse()
        out = r.status, r.read().decode(errors="replace"), r
        c.close()
        return out


class TestAuth(Base):
    def test_open_without_key(self):
        """不要口令：不带任何 cookie 直接能看；根路径 / 跳转到会话界面 /s。"""
        code, _, r = self.req("GET", "/")
        self.assertEqual((code, r.getheader("Location")), (302, "/s"))
        code, body, _ = self.req("GET", "/s")
        self.assertEqual(code, 200)
        self.assertNotIn('name="k"', body)

    def test_old_k_link_strips_param(self):
        code, _, r = self.req("GET", "/docs?k=whatever")
        self.assertEqual((code, r.getheader("Location"), r.getheader("Set-Cookie")), (302, "/docs", None))

    def test_redirect_never_leaves_site(self):
        code, _, r = self.req("GET", "//evil.example/x?k=1")
        loc = r.getheader("Location")
        self.assertEqual(code, 302)
        self.assertTrue(loc.startswith("/") and not loc.startswith("//"), loc)

    def test_missing_key_503(self):
        self.keyf.unlink()
        self.assertEqual(self.req("GET", "/")[0], 503)

    def test_wrong_host_404_and_csp(self):
        self.assertEqual(self.req("GET", "/", Host="evil.example")[0], 404)
        h = self.req("GET", "/")[2]
        self.assertIn("frame-ancestors 'none'", h.getheader("Content-Security-Policy"))
        self.assertEqual(h.getheader("X-Content-Type-Options"), "nosniff")

    def test_write_methods_405(self):
        for m in ("PUT", "DELETE", "PATCH"):
            self.assertEqual(self.req(m, "/")[0], 405, m)

    def test_head_no_body(self):
        code, body, _ = self.req("HEAD", "/s")
        self.assertEqual((code, body), (200, ""))


class TestGzip(Base):
    def test_big_text_gzipped_only_when_asked(self):
        import gzip
        _, plain, r0 = self.req("GET", "/docs")
        self.assertIsNone(r0.getheader("Content-Encoding"))
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("GET", "/docs", headers={"Accept-Encoding": "gzip"})
        r = c.getresponse()
        raw = r.read()
        self.assertEqual((r.getheader("Content-Encoding"), r.getheader("Vary")), ("gzip", "Accept-Encoding"))
        self.assertTrue(gzip.decompress(raw).decode().startswith("<!doctype html>"))  # 页面里嵌了当前时间，两次请求不逐字相同
        self.assertLess(len(raw), len(plain.encode()))
        c.close()
        c = http.client.HTTPConnection(self.host, timeout=5)  # 小响应和图片不压
        c.request("GET", "/f/tower/a.png", headers={"Accept-Encoding": "gzip"})
        self.assertIsNone(c.getresponse().getheader("Content-Encoding"))
        c.close()


class TestFiles(Base):
    def test_blocked_paths_404(self):
        for p in ("/f/tower/../x", "/f/tower/%2e%2e/secret.html", "/f/tower/link.html", "/f/tower/_brief.md",
                  "/f/tower/a.md", "/f/tower/x.json", "/f/tower/.hidden.html", "/f/nope/a.png", "/other"):
            self.assertEqual(self.req("GET", p)[0], 404, p)

    def test_ok_files(self):
        code, body, r = self.req("GET", "/f/tower/%238%20y.html")
        self.assertEqual(code, 200)
        self.assertTrue(body.startswith("<p>new</p>"))  # 末尾另有 mirror_live 注入的脚本
        self.assertEqual(r.getheader("Content-Type"), "text/html; charset=utf-8")
        code, _, r = self.req("GET", "/f/tower/a.png")
        self.assertEqual((code, r.getheader("Content-Type")), (200, "image/png"))

    def test_docs_page_data(self):
        code, page, r = self.req("GET", "/docs/r")
        self.assertEqual(code, 200)
        self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
        d = json.loads(page.split('id="dd">', 1)[1].split("</script>", 1)[0])
        self.assertEqual([x["title"] for x in d["hist"]["closed"]], ["y", "x"])  # 没有在跑的线：都进历史，最新在前
        self.assertEqual([(c["col"], c["n"]) for c in d["cab"]], [("kehu", 1)])  # 子目录里的页也算；目录不存在的栏目不出
        self.assertNotIn("_brief", page)


class TestNet(unittest.TestCase):
    def test_check_ip(self):
        for bad in ("0.0.0.0", "127.0.0.2", "8.8.8.8", "169.254.1.1"):  # 回环只放 127.0.0.1
            with self.assertRaises(SystemExit, msg=bad):
                srv.check_ip(bad)
        for ok in ("192.168.1.20", "10.0.0.5", "100.64.0.5", "127.0.0.1"):
            self.assertEqual(srv.check_ip(ok), ok)

    def test_drifted(self):
        with mock.patch.object(srv, "resolve", side_effect=lambda b: {"en0": "192.168.1.20"}.get(b)):
            self.assertFalse(srv.drifted(["en0"], ["192.168.1.20"]))
            self.assertTrue(srv.drifted(["en0"], ["192.168.2.99"]))
            self.assertTrue(srv.drifted(["en0", "tailscale"], ["192.168.1.20", "100.1.1.1"]))  # 取不到
            self.assertFalse(srv.drifted(["en0", "tailscale"], ["192.168.1.20", None]))  # 一直没连不反复重启

    def test_watchdog_needs_three_in_a_row(self):
        seq = iter([True, False, True, True, True])  # 偶发一次不算；连续 3 次才重启
        with mock.patch.object(srv.time, "sleep"), mock.patch.object(srv, "drifted", side_effect=lambda *a: next(seq)), \
                mock.patch.object(srv, "resolve", return_value=None), \
                mock.patch.object(srv, "_malloc", "0"), mock.patch.object(srv.os, "execve", side_effect=SystemExit) as ex:
            with self.assertRaises(SystemExit):
                srv.watchdog(["en0"], ["1.1.1.1"])
        ex.assert_called_once()
        self.assertEqual(ex.call_args.args[2]["MallocLargeCache"], "0")  # 启动时摘掉的内存设置，重启自己要带回去

    def test_resolve(self):
        self.assertEqual(srv.resolve("10.0.0.5"), "10.0.0.5")
        def fake_run(*args):
            if args == ("tailscale", "status", "--json"):
                return json.dumps({"BackendState": "Running"})
            if args == ("tailscale", "ip", "-4"):
                return "100.1.1.1\nfd7a::1"
            return ""
        with mock.patch.object(srv, "_run", side_effect=fake_run):
            self.assertEqual(srv.resolve("tailscale"), "100.1.1.1")
            self.assertIsNone(srv.resolve("en0"))

    def test_resolve_tailscale_stopped_returns_none_even_if_ip_cached(self):
        """Tailscale stopped 时 tailscale ip -4 仍可能报旧 IP，resolve 必须返回 None 以免误绑或 watchdog 漏检。"""
        def fake_run(*args):
            if args == ("tailscale", "status", "--json"):
                return json.dumps({"BackendState": "Stopped"})
            if args == ("tailscale", "ip", "-4"):
                return "100.101.102.103\n"
            return ""
        with mock.patch.object(srv, "_run", side_effect=fake_run):
            self.assertFalse(srv.tailscale_running())
            self.assertIsNone(srv.resolve("tailscale"))
        with mock.patch.object(srv, "_run", return_value="not-json"):
            self.assertFalse(srv.tailscale_running())

    def test_bind_servers_skips_failed_ip_and_watchdog_detects_recovery(self):
        """8792 启动时 tailscale 绑定失败（OSError）不崩；bound 对应槽位记 None，tailscale 恢复后 drifted 返回 True。"""
        class FakeSrv:
            def __init__(self, addr, handler):
                if addr[0] == "100.101.102.103":
                    raise OSError(49, "Can't assign requested address")
                self.addr = addr
                self.hosts = set()

        with mock.patch("builtins.print"):
            servers, bound = srv.bind_servers(
                ["192.168.2.50", "100.101.102.103", "127.0.0.1"],
                8792,
                {"127.0.0.1:8792"},
                server_cls=FakeSrv,
            )
        self.assertEqual([ip for ip, _ in servers], ["192.168.2.50", "127.0.0.1"])
        self.assertEqual(bound, ["192.168.2.50", None, "127.0.0.1"])
        # Tailscale 仍 stopped：不漂移、不反复重启
        with mock.patch.object(srv, "resolve", side_effect=lambda b: {"en0": "192.168.2.50", "127.0.0.1": "127.0.0.1"}.get(b)):
            self.assertFalse(srv.drifted(["en0", "tailscale", "127.0.0.1"], bound))
        # Tailscale 恢复 Running（None -> 100.101.102.103）：drifted 检出并触发重绑
        with mock.patch.object(srv, "resolve", side_effect=lambda b: {"en0": "192.168.2.50", "tailscale": "100.101.102.103", "127.0.0.1": "127.0.0.1"}.get(b)):
            self.assertTrue(srv.drifted(["en0", "tailscale", "127.0.0.1"], bound))

    def test_bind_servers_eaddrinuse_does_not_trigger_drift_loop(self):
        """端口被占（EADDRINUSE）跳过但不记 None，避免 watchdog 每 3 分钟无限 execv 循环。"""
        import errno
        class ConflictSrv:
            def __init__(self, addr, handler):
                if addr[0] == "100.101.102.103":
                    raise OSError(errno.EADDRINUSE, "Address already in use")
                self.hosts = set()

        with mock.patch("builtins.print"):
            servers, bound = srv.bind_servers(
                ["192.168.2.50", "100.101.102.103"], 8792, {"192.168.2.50:8792"}, server_cls=ConflictSrv
            )
        self.assertEqual([ip for ip, _ in servers], ["192.168.2.50"])
        self.assertEqual(bound, ["192.168.2.50", "100.101.102.103"])
        with mock.patch.object(srv, "resolve", side_effect=lambda b: {"en0": "192.168.2.50", "tailscale": "100.101.102.103"}.get(b)):
            self.assertFalse(srv.drifted(["en0", "tailscale"], bound))


if __name__ == "__main__":
    unittest.main()


class TestSessionsPage(Base):
    def setUp(self):
        super().setUp()
        proj = self.tmp / "proj" / "p"
        proj.mkdir(parents=True)
        (proj / "s1.jsonl").write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": "<b>问</b>"}, "timestamp": "t"}) + "\n"
            + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "答"}]}, "timestamp": "t"}) + "\n")
        panes = {"result": {"panes": [{"pane_id": "w1:p1", "workspace_id": "w1", "label": "甲", "agent_status": "working",
                                       "agent_session": {"value": "s1"}, "agent": "claude"}]}}
        spaces = {"result": {"workspaces": [{"workspace_id": "w1", "label": "一号", "number": 1}]}}
        self.fake = lambda *a: json.dumps(panes if a[0] == "pane" else spaces)
        for p in (mock.patch.dict(os.environ, {"TOWER_CLAUDE_PROJECTS": str(self.tmp / "proj"), "TOWER_TASKS_FILE": str(self.tmp / "no-tasks.json"),
                                       "TOWER_BOARD_STATUS_DIR": str(self.tmp / "no-status")}),
                  mock.patch.object(srv.sess.pb, "_herdr", self.fake)):
            p.start()
            self.addCleanup(p.stop)

    def test_list(self):
        code, body, _ = self.req("GET", "/s")
        self.assertEqual(code, 200)
        self.assertIn("一号", body)
        self.assertIn('href="/s/w1%3Ap1"', body)
        self.assertIn('<nav class="tn"', body)  # 一级页面：统一导航（看板/会话/公司/讲解页）
        self.assertNotIn('class="sec"', body)  # 会话页是按 space 分组的普通列表，D3 分段在看板

    def test_chat(self):
        code, body, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        self.assertIn("&lt;b&gt;问&lt;/b&gt;", body)
        self.assertIn(f'<form class="say" id="say" data-tok="{srv.csrf(KEY)}"', body)  # 手机回复输入框（后面还带运行时属性）
        self.assertIn("答", body)
        self.assertNotIn('http-equiv="refresh"', body)
        # 「跳到 Mac 终端」按钮仍在标题栏（菜单里那两项已按 #H C 删掉，别再断言菜单里的 mi macbtn）
        self.assertIn('class="pill ico macbtn"', body)
        self.assertIn('data-body="{&quot;pane&quot;: &quot;w1:p1&quot;}"', body)
        self.assertIn(f'data-csrf="{srv.csrf(KEY)}"', body)

    def test_illegal_pane_stays_404(self):
        for p in ("/s/..%2f", "/s/w1%3Ap1%0a", "/s/a/b"):
            self.assertEqual(self.req("GET", p)[0], 404, p)

    def test_settings_panel_once_per_page_and_not_in_feed(self):
        for path in ("/s", *(["/c"] if has("company") else []), "/docs"):
            body = self.req("GET", path)[1]
            self.assertEqual((path, body.count('id="stg"'), body.count('id="tnSet"')), (path, 1, 1))
        for path in ("/c/m",):  # 长轮询片段会整块塞进页面，里面不能带导航和设置弹层
            code, body, _ = self.req("GET", path)
            if code == 200:
                self.assertNotIn("stg", json.loads(body)["html"], path)

    def test_herdr_down(self):
        with mock.patch.object(srv.sess.pb, "_herdr", lambda *a: None):
            code, body, _ = self.req("GET", "/s")
        self.assertEqual(code, 200)
        self.assertIn("herdr 不可用", body)


class TestQuotaRoutes(Base):
    def test_quota_page_renders_cards_title_and_current_nav(self):
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "line", return_value="QCARDS"):
            code, page, r = self.req("GET", "/quota")
        self.assertEqual(code, 200)
        self.assertIn("<title>额度总览</title>", page)
        self.assertIn('href="/quota" aria-current=page', page)
        self.assertIn("QCARDS", page)
        self.assertIn("connect-src 'self'", r.getheader("Content-Security-Policy"))

    def test_quota_page_empty_state_message(self):
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "line", return_value=""):
            code, page, _ = self.req("GET", "/quota")
        self.assertEqual(code, 200)
        self.assertIn("暂未读取到额度数据", page)

    def test_quota_json_feed_html_field(self):
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "line", return_value="QCARDS"):
            code, body, r = self.req("GET", "/quota/m")
        self.assertEqual((code, r.getheader("Content-Type")), (200, "application/json"))
        self.assertIn("QCARDS", json.loads(body)["html"])

    def test_quota_head_no_body_and_host_guard(self):
        self.assertEqual(self.req("HEAD", "/quota")[:2], (200, ""))
        self.assertEqual(self.req("GET", "/quota", Host="evil.example")[0], 404)
        self.assertEqual(self.req("GET", "/quota/m", Host="evil.example")[0], 404)

    def test_quota_routes_read_only(self):
        self.assertEqual(self.req("POST", "/quota/m")[0], 404)
        self.assertEqual(self.req("PUT", "/quota")[0], 405)

class TestOpenWorktreeRoute(Base):
    """POST /open-worktree：沿用 Host/Origin/CSRF；目录只从服务端查到的 pane cwd 取，请求只认 pane。"""

    def post(self, body, path="/open-worktree", **hdr):
        h = {"Content-Type": "application/json", "Origin": "http://" + self.host,
             "X-Board-Token": srv.csrf(KEY), **hdr}
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("POST", path, body=json.dumps(body), headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode(errors="replace")
        c.close()
        return out

    def test_requires_csrf_and_origin(self):
        for hdr in ({"X-Board-Token": ""}, {"X-Board-Token": "wrong"}, {"Origin": "http://evil.example"}):
            with self.subTest(hdr=hdr):
                self.assertIn(self.post({"pane": "w3J:p2A"}, **hdr)[0], (403, 404))
        self.assertEqual(self.post({"pane": "w3J:p2A"}, Host="evil.example")[0], 404)

    def test_pane_lookup_and_cwd_come_from_server(self):
        pane = {"id": "w3J:p2A", "cwd": str(self.tmp / "tower")}
        with mock.patch.object(srv.sess, "sessions", return_value=[("t", [pane])]), \
             mock.patch.object(srv.open_ws, "handle", return_value=(200, "已提交 Lite 启动请求：/x")) as h:
            code, body = self.post({"pane": "w3J:p2A"})
        self.assertEqual((code, body), (200, "已提交 Lite 启动请求：/x"))
        self.assertEqual(h.call_args[0][0], {"pane": "w3J:p2A"})
        self.assertEqual(h.call_args[0][1]["cwd"], str(self.tmp / "tower"))

    def test_unknown_pane_is_not_forwarded(self):
        with mock.patch.object(srv.open_ws, "handle", return_value=(404, "找不到这个会话")) as h:
            self.assertEqual(self.post({"pane": "w3J:p2A"})[0], 404)  # herdr 不可用，pane 取不到
        self.assertIsNone(h.call_args[0][1])

    def test_rejects_launch_fields_outside_pane(self):
        pane = {"id": "w3J:p2A", "cwd": str(self.tmp / "tower")}
        with mock.patch.object(srv.sess, "sessions", return_value=[("t", [pane])]):
            for extra in ({"cwd": "/tmp"}, {"app": "/Applications/Lite.app"}, {"exe": "/bin/sh"}, {"path": "a.py"}):
                with self.subTest(extra=extra):
                    self.assertEqual(self.post({"pane": "w3J:p2A", **extra})[0], 400)

    def test_old_open_file_route_removed(self):
        self.assertEqual(self.post({"pane": "w3J:p2A"}, path="/open-file")[0], 404)
