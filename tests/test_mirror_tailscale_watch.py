"""mirror_tailscale_watch：Tailscale 连接方式记录器（全 mock，不调 tailscale / ping）。"""
import io, json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tower_plugins.remote_link.mirror_tailscale_watch as W  # noqa: E402


def status(cur="", active=True, online=True, addrs=("1.2.3.4:41641",)):
    return {"BackendState": "Running", "Self": {"Addrs": list(addrs), "Relay": "sfo"},
            "Peer": {"k": {"DNSName": "iphone.tail.ts.net.", "HostName": "localhost", "TailscaleIPs": ["100.1.1.1"],
                           "CurAddr": cur, "Relay": "hkg", "PeerRelay": "", "Active": active, "Online": online}}}


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_LOG_DIR": t.name})
        p.start()
        self.addCleanup(p.stop)

    def text(self):
        p = self.dir / W.LOG_NAME
        return p.read_text(encoding="utf-8") if p.exists() else ""


class TestPath(unittest.TestCase):
    def test_peer_paths(self):
        for kw, want in (({"cur": "[2409::1]:41641"}, "direct"), ({"cur": ""}, "relay:hkg"),
                         ({"active": False}, "idle"), ({"online": False}, "offline")):
            self.assertEqual(W.peers(status(**kw))["iphone"]["path"], want)

    def test_ping_summary_keeps_loss_and_latency(self):
        out = "100 packets transmitted, 91 packets received, 9.0% packet loss\nround-trip min/avg/max/stddev = 244.6/253.6/263.8/4.0 ms\n"
        self.assertEqual(W.ping_summary(out), "loss=9.0% avg=253.6ms max=263.8ms")
        self.assertEqual(W.ping_summary("6 packets transmitted, 0 packets received, 100.0% packet loss"), "loss=100.0%")
        self.assertEqual(W.ping_summary(""), "无结果")


class TestStep(Base):
    def run_steps(self, *steps):
        w = W.Watch()
        with mock.patch.object(W, "diagnose") as diag:
            for now, st in steps:
                with mock.patch.object(W, "read_status", return_value=st), mock.patch.object(w, "_quiet_status", return_value=st):
                    w.step(now)
        return diag

    def test_relay_to_direct_logged_once_each(self):
        diag = self.run_steps((0, status()), (15, status()), (30, status(cur="[2409::1]:41641")), (45, status(cur="[2409::1]:41641")))
        lines = [x for x in self.text().splitlines() if " path " in x]
        self.assertEqual(len(lines), 2)
        self.assertIn("from=- to=relay:hkg", lines[0])
        self.assertIn("from=relay:hkg to=direct addr=[2409::1]:41641", lines[1])
        self.assertEqual(diag.call_count, 1)  # 冷却内不重复诊断

    def test_long_relay_rediagnosed_after_cooldown(self):
        self.assertEqual(self.run_steps((0, status()), (W.DIAG_EVERY + 1, status())).call_count, 2)

    def test_idle_offline_direct_never_diagnosed(self):
        """没在用时不去戳手机，免得费电。"""
        diag = self.run_steps((0, status(active=False)), (15, status(online=False)), (30, status(cur="1.1.1.1:1")))
        diag.assert_not_called()

    def test_status_failure_logged_on_change_not_every_round(self):
        self.run_steps((0, None), (15, None), (30, status()))
        self.assertEqual(self.text().count("status_fail"), 1)
        self.assertEqual(self.text().count("status_ok"), 1)

    def test_local_address_change_logged_but_port_change_ignored(self):
        self.run_steps((0, status(active=False)), (15, status(active=False, addrs=("1.2.3.4:9",))),
                       (30, status(active=False, addrs=("5.6.7.8:9",))))
        self.assertEqual(self.text().count(" self_addrs "), 2)


class TestNames(Base):
    def test_device_named_like_log_parameter_does_not_crash(self):
        st = status(active=False)
        st["Peer"]["k"]["DNSName"] = "event.tail.ts.net."
        with mock.patch.object(W, "read_status", return_value=st):
            W.Watch().step(0)
        self.assertIn("alive peers=event:idle", self.text())


class TestCommand(Base):
    def fake_bin(self, name, body):
        f = self.dir / name
        f.write_text("#!/bin/sh\n" + body)
        f.chmod(0o755)
        return str(f)

    def test_failure_records_rc_and_stderr(self):
        bad = self.fake_bin("bad", "echo boom >&2; echo x >&2; exit 3\n")
        self.assertEqual(W.cmd("r1", [bad, "status"], 5), "")
        self.assertRegex(self.text(), r"\[r1\] cmd_fail cmd=\S+/bad status rc=3 err=boom")

    def test_timeout_keeps_output_and_kills_process_behind_wrapper(self):
        pidfile = self.dir / "pid"
        # 直接用 /bin/sh -c 并给 4 秒：新建脚本首次执行要过系统检查，高负载下 1 秒内可能还没启动
        slow = ["/bin/sh", "-c", f"echo part; /bin/sleep 60 & echo $! > {pidfile}; wait"]
        self.assertEqual(W.cmd("r1", slow, 4), "part\n")
        self.assertIn("rc=timeout", self.text())
        pid = int(pidfile.read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail("超时后底层进程仍在")

    def test_diagnose_survives_all_commands_failing(self):
        with mock.patch.object(W, "_exec", return_value=("", "FileNotFoundError", "tailscale")):
            W.diagnose("r9", "iphone", {"ip": "100.1.1.1", "relay": "hkg"})
        self.assertIn("[r9] diag_done", self.text())

    def test_endpoints_never_leak_other_netmap_fields(self):
        nm = json.dumps({"PrivateKey": "SECRET", "Peers": [{"Name": "iphone.tail.ts.net.", "Endpoints": ["9.9.9.9:1"], "Key": "SECRET"}]})
        with mock.patch.object(W, "_exec", side_effect=lambda args, t: (nm if "netmap" in args else "", 0, "")):
            W.diagnose("r1", "iphone", {"ip": "100.1.1.1", "relay": "hkg"})
        self.assertIn("9.9.9.9:1", self.text())
        self.assertNotIn("SECRET", self.text())

    def test_credentials_masked(self):
        W.log("r", "tslog", line="magicsock tskey-auth-abc123 privkey:deadbeef end")
        self.assertNotIn("abc123", self.text())
        self.assertNotIn("deadbeef", self.text())
        self.assertIn("end", self.text())

    def test_unwritable_log_reports_once_until_recovered(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"TOWER_LOG_DIR": "/dev/null/x"}), mock.patch.object(sys, "stderr", err):
            for _ in range(5):
                W.log("r", "x")
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        W.log("r", "x")
        self.assertFalse(W._write_failed)


class TestStream(Base):
    def test_keeps_connection_lines_and_folds_repeats(self):
        gone = "magicsock: derp-20 does not know about peer [DtqHb], removing route\n"
        W.pump([gone, gone, gone, "ipn: unrelated\n", "magicsock: disco: node [x] now using 1.1.1.1:1\n"], "s1")
        t = self.text()
        self.assertEqual(t.count("does not know about peer"), 1)
        self.assertIn("repeat=2", t)
        self.assertIn("now using 1.1.1.1:1", t)
        self.assertNotIn("unrelated", t)


class TestStreamError(Base):
    def test_read_error_still_kills_old_process(self):
        stop, holder = threading.Event(), {}
        fake = self.dir / "tailscale"
        fake.write_text("#!/bin/sh\n/bin/sleep 60\n")
        fake.chmod(0o755)

        def boom(*_):
            stop.set()
            raise OSError("pipe")
        with mock.patch.dict(os.environ, {"PATH": f"{self.dir}:/usr/bin:/bin"}), mock.patch.object(W, "pump", boom):
            W.stream(stop, holder)
        self.assertIsNotNone(holder["proc"].poll())
        self.assertIn("stream_fail", self.text())


class TestStop(Base):
    def test_stop_kills_real_process_behind_wrapper(self):
        """/usr/local/bin/tailscale 是壳脚本：只停外壳会留下真正的日志进程，且管道不关、线程退不出。"""
        fake = self.dir / "tailscale"
        fake.write_text("#!/bin/sh\n/bin/sleep 60\necho never\n")
        fake.chmod(0o755)
        stop, holder = threading.Event(), {}
        with mock.patch.dict(os.environ, {"PATH": f"{self.dir}:/usr/bin:/bin"}):
            t = threading.Thread(target=W.stream, args=(stop, holder), daemon=True)
            t.start()
            for _ in range(100):
                if "stream_start" in self.text():
                    break
                time.sleep(0.05)
            time.sleep(0.3)
            stop.set()
            W.kill_stream(holder)
            t.join(5)
        self.assertFalse(t.is_alive())
        self.assertIn("stream_exit", self.text())


class TestRotate(Base):
    def test_log_is_bounded(self):
        with mock.patch.object(W, "LOG_MAX", 200):
            for i in range(50):
                W.log("r", "x", i=i)
        self.assertLess((self.dir / W.LOG_NAME).stat().st_size, 400)
        self.assertTrue((self.dir / (W.LOG_NAME + ".1")).exists())


if __name__ == "__main__":
    unittest.main()
