"""mirror_tunnel_watch：从 cloudflared 日志解析 trycloudflare 地址、变化检测、Bark 通知（全 mock，不起 cloudflared）。"""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tower_plugins.remote_link.mirror_tunnel_watch as W

LINE = "2026-11-19T09:00:00Z INF |  https://random-words-here.trycloudflare.com                          |"


class TestParse(unittest.TestCase):
    def test_extracts_url(self):
        self.assertEqual(W.parse_url(LINE), "https://random-words-here.trycloudflare.com")

    def test_last_url_wins_and_noise_ignored(self):
        self.assertIsNone(W.parse_url("INF Requesting new quick Tunnel on trycloudflare.com..."))
        self.assertIsNone(W.parse_url("https://api.trycloudflare.com/tunnel"))  # 控制面地址不是隧道
        self.assertEqual(W.parse_url("a https://one-two.trycloudflare.com b https://three-four.trycloudflare.com"),
                         "https://three-four.trycloudflare.com")

    def test_lookalike_not_matched(self):
        self.assertIsNone(W.parse_url("https://x.trycloudflare.com.evil.com"))


class TestUpdate(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name) / "tunnel-url"
        self.notify = mock.Mock()

    def test_new_url_recorded_and_notified(self):
        self.assertTrue(W.update("https://a-b.trycloudflare.com", self.f, self.notify))
        self.assertEqual(self.f.read_text().strip(), "https://a-b.trycloudflare.com")
        self.notify.assert_called_once()
        self.assertIn("https://a-b.trycloudflare.com", self.notify.call_args.args[1])

    def test_same_url_not_notified(self):
        self.f.write_text("https://a-b.trycloudflare.com\n")
        self.assertFalse(W.update("https://a-b.trycloudflare.com", self.f, self.notify))
        self.notify.assert_not_called()

    def test_changed_url_notified_again(self):
        self.f.write_text("https://a-b.trycloudflare.com\n")
        self.assertTrue(W.update("https://c-d.trycloudflare.com", self.f, self.notify))
        self.notify.assert_called_once()
        self.assertEqual(self.f.read_text().strip(), "https://c-d.trycloudflare.com")

    def test_notify_failure_does_not_raise_and_still_records(self):
        self.notify.side_effect = RuntimeError("boom")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(W.update("https://a-b.trycloudflare.com", self.f, self.notify))
        self.assertTrue(self.f.exists())


class TestBarkSafety(unittest.TestCase):
    def test_no_bark_env_only_records_no_error(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        f = Path(t.name) / "u"
        with mock.patch.dict(os.environ, {"TOWER_BARK_ENV": str(Path(t.name) / "none.env")}), \
                mock.patch.dict(os.environ, {"BARK_KEY": ""}):
            self.assertTrue(W.update("https://a-b.trycloudflare.com", f))  # 默认 notify=tg_bark.notify，没 key 静默
        self.assertTrue(f.exists())

    def test_notify_text_never_contains_key(self):
        """走默认 notify（tg_bark.notify）路径：假 key 只经环境变量进 tg_bark，发出去的标题/正文里不能有它。"""
        import sys
        sys.path.insert(0, str(Path(W.__file__).resolve().parents[4] / "skills/central-hub/scripts"))
        import tg_bark
        sent = []
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        with mock.patch.dict(os.environ, {"BARK_KEY": "KEY-SECRET-123"}), \
                mock.patch.object(tg_bark, "bark_notify", lambda *args: sent.append(args)):
            self.assertTrue(W.update("https://a-b.trycloudflare.com", Path(t.name) / "u"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], "tunnel")   # 设置里能单独关
        self.assertIn("a-b.trycloudflare.com", sent[0][1])
        self.assertNotIn("KEY-SECRET", repr(sent))


class TestRun(unittest.TestCase):
    def test_pump_lines_logs_and_updates(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        f, log = Path(t.name) / "u", Path(t.name) / "log"
        notify = mock.Mock()
        W.pump(["noise\n", LINE + "\n", "tail\n"], f, log, notify)
        self.assertEqual(notify.call_count, 1)
        self.assertIn("noise", log.read_text())
        self.assertEqual(f.read_text().strip(), "https://random-words-here.trycloudflare.com")

    def test_cmd_uses_loopback_http2(self):
        cmd = W.cloudflared_cmd(8792)
        self.assertEqual(cmd[1:], ["tunnel", "--url", "http://127.0.0.1:8792", "--protocol", "http2"])

    def test_pump_detects_fatal_tunnel_not_found_and_stops(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        f, log = Path(t.name) / "u", Path(t.name) / "log"
        notify, fatals = mock.Mock(), []
        lines = [
            LINE + "\n",
            '2026-11-27T17:47:12Z ERR failed to serve incoming request error="Unauthorized: Tunnel not found"\n',
            '2026-11-27T17:47:12Z ERR Register tunnel error from server side error="Unauthorized: Tunnel not found"\n',
            "should-not-be-read\n",
        ]
        reason = W.pump(lines, f, log, notify=notify, on_fatal=fatals.append)
        self.assertEqual(reason, "fatal_log")
        self.assertEqual(len(fatals), 1)
        self.assertIn("Unauthorized: Tunnel not found", fatals[0])
        self.assertNotIn("should-not-be-read", log.read_text())

    def test_registered_connection_resets_single_fatal_hit(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        f, log = Path(t.name) / "u", Path(t.name) / "log"
        lines = [
            'ERR failed to serve incoming request error="Unauthorized: Tunnel not found"\n',
            "INF Registered tunnel connection connIndex=0\n",
            'ERR failed to serve incoming request error="Unauthorized: Tunnel not found"\n',
        ]
        self.assertEqual(W.pump(lines, f, log, notify=mock.Mock()), "eof")


class TestProbeAndHealth(unittest.TestCase):
    def test_is_fatal_log(self):
        self.assertTrue(W.is_fatal_log('ERR failed error="Unauthorized: Tunnel not found"'))
        self.assertTrue(W.is_fatal_log('ERR Register tunnel error from server side error="Unauthorized: Tunnel not found"'))
        self.assertFalse(W.is_fatal_log('ERR Incoming request ended abruptly: context canceled'))
        self.assertFalse(W.is_fatal_log(""))

    def test_probe_url_success_and_http_error(self):
        class FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        seen = {}
        def fake_open(req, timeout=10):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            return FakeResp()

        ok, detail = W.probe_url("https://a-b.trycloudflare.com", token="tok123", opener=fake_open)
        self.assertTrue(ok)
        self.assertEqual(detail, "HTTP 200")
        self.assertEqual(seen["url"], "https://a-b.trycloudflare.com/manifest.webmanifest")
        self.assertEqual(seen["auth"], "Bearer tok123")

        def fail_530(req, timeout=10):
            raise W.urllib.error.HTTPError(req.full_url, 530, "Origin Error", {}, None)

        ok, detail = W.probe_url("https://a-b.trycloudflare.com", token="tok123", opener=fail_530)
        self.assertFalse(ok)
        self.assertEqual(detail, "HTTP 530")

        ok, detail = W.probe_url("", token="tok123")
        self.assertFalse(ok)
        self.assertEqual(detail, "no_url")

        ok, detail = W.probe_url("https://a-b.trycloudflare.com", token="")
        self.assertFalse(ok)
        self.assertEqual(detail, "missing_token")

    def test_health_triggers_restart_and_single_alert_with_cooldown(self):
        h = W.TunnelHealth(fail_threshold=3, alert_cooldown=1800)
        h.set_url("https://a-b.trycloudflare.com")
        self.assertEqual((h.record_probe(False, "HTTP 530", now=10)["restart"],
                          h.record_probe(False, "HTTP 530", now=20)["restart"]), (False, False))
        r3 = h.record_probe(False, "HTTP 530", now=30)
        self.assertTrue(r3["restart"])
        self.assertTrue(r3["alert"])
        # 冷却期内再次连败 3 次：仍触发重启，但不重复刷屏告警
        for t in (40, 50):
            h.record_probe(False, "HTTP 530", now=t)
        r6 = h.record_probe(False, "HTTP 530", now=60)
        self.assertTrue(r6["restart"])
        self.assertFalse(r6["alert"])
        # 恢复后再故障：重新允许告警
        self.assertFalse(h.record_probe(True, "HTTP 200", now=70)["restart"])
        for t in (80, 90):
            h.record_probe(False, "URLError", now=t)
        r9 = h.record_probe(False, "URLError", now=100)
        self.assertTrue(r9["restart"])
        self.assertTrue(r9["alert"])

    def test_health_record_exit_alerts_and_backs_off(self):
        h = W.TunnelHealth(fail_threshold=3, alert_cooldown=1800)
        e1 = h.record_exit("eof", 1, now=10)
        e2 = h.record_exit("fatal_log", -15, now=20)
        e3 = h.record_exit("fatal_log", -15, now=30)
        self.assertFalse(e1["alert"])
        self.assertFalse(e2["alert"])
        self.assertTrue(e3["alert"])
        self.assertGreater(e3["backoff"], e1["backoff"])

    def test_alert_down_includes_url_and_detail_and_never_raises(self):
        notify = mock.Mock()
        W.alert_down("https://a-b.trycloudflare.com", "HTTP 530", notify=notify)
        notify.assert_called_once()
        title, body = notify.call_args.args
        self.assertIn("隧道", title)
        self.assertIn("https://a-b.trycloudflare.com", body)
        self.assertIn("HTTP 530", body)

        notify.side_effect = RuntimeError("bark down")
        with contextlib.redirect_stderr(io.StringIO()):
            W.alert_down("https://a-b.trycloudflare.com", "HTTP 530", notify=notify)

    def test_run_restarts_on_fatal_log_and_updates_url(self):
        """端到端模拟 run()：第 1 个子进程出 URL1 后刷 Unauthorized: Tunnel not found，watch 自动重启第 2 个拿到 URL2 并推通知。"""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        local = Path(t.name)
        notified = []

        class FakeProc:
            def __init__(self, pid, lines, on_end=None):
                self.pid = pid
                self.stdout = iter(lines)
                self._rc = None
                self._on_end = on_end

            def poll(self):
                return self._rc

            def terminate(self):
                if self._rc is None:
                    self._rc = -15

            def kill(self):
                self._rc = -9

            def wait(self, timeout=None):
                if self._rc is None:
                    self._rc = 0
                if self._on_end:
                    self._on_end()
                return self._rc

        procs = []
        def fake_popen(cmd, **kw):
            idx = len(procs)
            if idx == 0:
                p = FakeProc(1001, [
                    "2026-11-28T00:00:00Z INF | https://old-one.trycloudflare.com |\n",
                    '2026-11-28T00:01:00Z ERR failed error="Unauthorized: Tunnel not found"\n',
                    '2026-11-28T00:01:01Z ERR Register tunnel error from server side error="Unauthorized: Tunnel not found"\n',
                ])
            else:
                # 第 2 个拿到新 URL 后触发 SIGTERM 语义（模拟外部停机）退出循环
                p = FakeProc(1002, [
                    "2026-11-28T00:01:05Z INF | https://new-two.trycloudflare.com |\n",
                ])
            procs.append(p)
            return p

        orig_event = W.threading.Event
        events = []
        def make_event():
            e = orig_event()
            events.append(e)
            return e

        def fake_notify(title, text):
            notified.append((title, text))
            if "new-two.trycloudflare.com" in text and events:
                events[0].set()

        with mock.patch.object(W, "repo_local", return_value=local), \
                mock.patch.object(W.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(W.threading, "Event", side_effect=make_event), \
                mock.patch.object(W, "RESTART_BACKOFF", 0.01):
            rc = W.run(port=8792, probe_interval=60, notify=fake_notify)

        self.assertEqual(rc, 0)
        self.assertEqual(len(procs), 2)
        self.assertEqual((local / "tunnel-url").read_text().strip(), "https://new-two.trycloudflare.com")
        self.assertEqual(len(notified), 2)
        self.assertIn("old-one.trycloudflare.com", notified[0][1])
        self.assertIn("new-two.trycloudflare.com", notified[1][1])
        self.assertIn("fatal log detected", (local / "tunnel-watch.log").read_text())

    def test_run_probe_failure_triggers_alert_and_restart(self):
        """端到端模拟 _probe_loop：探测连续失败 3 次触发告警并 terminate 子进程重启，且日志不泄露 token。"""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        local = Path(t.name)
        notified = []

        class BlockingProc:
            def __init__(self, pid, url):
                self.pid = pid
                self._dead = W.threading.Event()
                self._rc = None
                self.url = url
                self.stdout = self._gen()

            def _gen(self):
                yield f"2026-11-28T00:00:00Z INF | {self.url} |\n"
                self._dead.wait(timeout=5)

            def poll(self):
                return self._rc

            def terminate(self):
                if self._rc is None:
                    self._rc = -15
                self._dead.set()

            def kill(self):
                self._rc = -9
                self._dead.set()

            def wait(self, timeout=None):
                self._dead.set()
                return self._rc or 0

        procs = []
        orig_event = W.threading.Event
        events = []

        def make_event():
            e = orig_event()
            events.append(e)
            return e

        def fake_popen(cmd, **kw):
            url = "https://bad-one.trycloudflare.com" if not procs else "https://good-two.trycloudflare.com"
            p = BlockingProc(2001 + len(procs), url)
            procs.append(p)
            return p

        def fake_notify(title, text):
            notified.append((title, text))
            if "good-two.trycloudflare.com" in text and events:
                events[0].set()
                procs[-1].terminate()

        with mock.patch.object(W, "repo_local", return_value=local), \
                mock.patch.object(W.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(W.threading, "Event", side_effect=make_event), \
                mock.patch.object(W, "STARTUP_GRACE", 0), \
                mock.patch.object(W, "RESTART_BACKOFF", 0.01):
            rc = W.run(port=8792, probe_interval=0.02, notify=fake_notify,
                       probe_fn=lambda u: (False, "HTTP 530"),
                       local_probe_fn=lambda: (True, "HTTP 200"))

        self.assertEqual(rc, 0)
        self.assertEqual(len(procs), 2)
        alerts = [b for title, b in notified if "不可达" in title]
        self.assertEqual(len(alerts), 1)
        self.assertIn("bad-one.trycloudflare.com", alerts[0])
        self.assertIn("HTTP 530", alerts[0])
        wlog = (local / "tunnel-watch.log").read_text()
        self.assertIn("probe triggered restart", wlog)
        self.assertNotIn("Bearer", wlog)

    def test_run_skips_restart_when_local_origin_down(self):
        """源站 8792 不可达时只告警不杀 cloudflared，避免反复换公网地址和 Bark 刷屏。"""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        local = Path(t.name)
        notified = []

        class BlockingProc:
            def __init__(self, pid):
                self.pid = pid
                self._dead = W.threading.Event()
                self._rc = None
                self.stdout = self._gen()

            def _gen(self):
                yield "2026-11-28T00:00:00Z INF | https://keep-me.trycloudflare.com |\n"
                self._dead.wait(timeout=5)

            def poll(self):
                return self._rc

            def terminate(self):
                if self._rc is None:
                    self._rc = -15
                self._dead.set()

            def kill(self):
                self._rc = -9
                self._dead.set()

            def wait(self, timeout=None):
                self._dead.set()
                return self._rc or 0

        procs = []
        orig_event = W.threading.Event
        events = []

        def make_event():
            e = orig_event()
            events.append(e)
            return e

        def fake_popen(cmd, **kw):
            p = BlockingProc(3001 + len(procs))
            procs.append(p)
            return p

        def fake_notify(title, text):
            notified.append((title, text))
            if "不可达" in title and events:
                events[0].set()
                procs[-1].terminate()

        with mock.patch.object(W, "repo_local", return_value=local), \
                mock.patch.object(W.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(W.threading, "Event", side_effect=make_event), \
                mock.patch.object(W, "STARTUP_GRACE", 0), \
                mock.patch.object(W, "RESTART_BACKOFF", 0.01):
            rc = W.run(port=8792, probe_interval=0.02, notify=fake_notify,
                       probe_fn=lambda u: (False, "HTTP 502"),
                       local_probe_fn=lambda: (False, "ConnectionRefusedError"))

        self.assertEqual(rc, 0)
        self.assertEqual(len(procs), 1)
        alerts = [b for title, b in notified if "不可达" in title]
        self.assertEqual(len(alerts), 1)
        self.assertIn("origin_down", alerts[0])
        self.assertIn("skip restart: local origin down", (local / "tunnel-watch.log").read_text())

    def test_is_tunnel_down_detail_excludes_local_tls_and_network_jitter(self):
        for yes in ("HTTP 530", "HTTP 502", "HTTP 503", "HTTP 521", "HTTP 522", "HTTP 524", "startup_timeout_no_url"):
            self.assertTrue(W.is_tunnel_down_detail(yes), yes)
        for no in (
            "URLError: <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING]>",
            "TimeoutError: timed out",
            "missing_token",
            "HTTP 404",
            "",
        ):
            self.assertFalse(W.is_tunnel_down_detail(no), no)

    def test_run_does_not_restart_on_local_tls_jitter(self):
        """本机出站代理/网络 TLS 抖动（SSL UNEXPECTED_EOF）绝不误杀 cloudflared 换域名、不刷告警。"""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        local = Path(t.name)
        notified = []
        probes = []

        class BlockingProc:
            def __init__(self, pid):
                self.pid = pid
                self._dead = W.threading.Event()
                self._rc = None
                self.stdout = self._gen()

            def _gen(self):
                yield "2026-12-02T00:00:00Z INF | https://stable-keep.trycloudflare.com |\n"
                self._dead.wait(timeout=5)

            def poll(self):
                return self._rc

            def terminate(self):
                if self._rc is None:
                    self._rc = -15
                self._dead.set()

            def kill(self):
                self._rc = -9
                self._dead.set()

            def wait(self, timeout=None):
                self._dead.set()
                return self._rc or 0

        procs = []
        orig_event = W.threading.Event
        events = []

        def make_event():
            e = orig_event()
            events.append(e)
            return e

        def fake_popen(cmd, **kw):
            p = BlockingProc(4001 + len(procs))
            procs.append(p)
            return p

        def fake_probe(u):
            probes.append(u)
            if len(probes) >= 5 and events:
                events[0].set()
                procs[-1].terminate()
            return False, "URLError: <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING]>"

        with mock.patch.object(W, "repo_local", return_value=local), \
                mock.patch.object(W.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(W.threading, "Event", side_effect=make_event), \
                mock.patch.object(W, "STARTUP_GRACE", 0), \
                mock.patch.object(W, "RESTART_BACKOFF", 0.01):
            rc = W.run(port=8792, probe_interval=0.02, notify=lambda t, b: notified.append((t, b)),
                       probe_fn=fake_probe, local_probe_fn=lambda: (True, "HTTP 200"))

        self.assertEqual(rc, 0)
        self.assertEqual(len(procs), 1)
        self.assertGreaterEqual(len(probes), 5)
        self.assertEqual([t for t, _ in notified if "不可达" in t], [])
        self.assertIn("probe skipped (non-tunnel error)", (local / "tunnel-watch.log").read_text())

    def test_named_tunnel_cmd_and_fixed_url(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        local = Path(t.name)
        with mock.patch.dict(os.environ, {"TOWER_TUNNEL_CONFIG": "", "TOWER_PUBLIC_HOSTS": ""}):
            self.assertIsNone(W.named_tunnel_config(local))
            self.assertEqual(W.named_tunnel_url(local), "")
        cfg = local / "cloudflared-named.yml"
        cfg.write_text("tunnel: test-id\n", encoding="utf-8")
        (local / "tunnel-custom-host").write_text("tower.example.xyz\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_TUNNEL_CONFIG", None)
            os.environ.pop("TOWER_PUBLIC_HOSTS", None)
            self.assertEqual(W.named_tunnel_config(local), cfg)
            self.assertEqual(W.named_tunnel_url(local), "https://tower.example.xyz")
            self.assertEqual(W.cloudflared_cmd(8792, config_file=cfg)[1:], ["tunnel", "--config", str(cfg), "run"])


if __name__ == "__main__":
    unittest.main()
