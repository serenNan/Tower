"""重启交接缓存：存得下、接得上；代码变了/太旧/来路不明不用；读失败不挡重启；归属扫描并发只列一次。"""
import os
import pickle
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/central-hub/scripts"))
import mirror_server as srv
import tower_app.features.web.chat.mirror_sessions as ms
import restart_mirror
import tower_app.features.web.core.mirror_warm_state as ws
import tower_plugins.docs.mirror_doc_authors as authors
import tower_app.features.web.home.line_bg as bg


class Handover(unittest.TestCase):
    def setUp(self):
        self.p = Path(self.enterContext(tempfile.TemporaryDirectory()), "w.pickle")
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_WARM_STATE": str(self.p)}))
        self.enterContext(mock.patch.object(ws, "collect", lambda s: None))
        self.enterContext(mock.patch.object(ms, "_SESSION_CACHE", (time.monotonic(), [("组", [])])))
        self.enterContext(mock.patch.dict(bg._cache, {"/x": "rec"}, clear=True))
        self.enterContext(mock.patch.dict(ws._crons()._CACHE, {"/c": {"lock": threading.Lock(), "rec": ("r",)}}, clear=True))
        self.log = []

    def load(self):
        bg._cache.clear(), ws._crons()._CACHE.clear()
        ms._SESSION_CACHE = None
        return ws.load(ms, self.log.append)

    def test_round_trip_once_and_snapshot_counts_as_expired(self):
        ws.dump(ms)
        self.assertEqual(self.p.stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.load(), self.log)
        self.assertEqual(bg._cache, {"/x": "rec"})
        self.assertEqual(ws._crons()._CACHE["/c"]["rec"], ("r",))
        self.assertEqual(ms._SESSION_CACHE[1], [("组", [])])
        self.assertGreater(time.monotonic() - ms._SESSION_CACHE[0], 2)  # 要准的请求照样重新发现
        self.assertFalse(self.p.exists())
        self.assertFalse(self.load())  # 用完即删，意外重启捡不到旧的

    def test_preview_leaves_the_live_file_alone(self):
        ws.dump(ms)
        with mock.patch.object(ws, "path", lambda: self.p), mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}):
            del os.environ["TOWER_WARM_STATE"]
            self.assertFalse(self.load())
        self.assertTrue(self.p.exists())

    def edit(self, **kw):
        ws.dump(ms)
        self.p.write_bytes(pickle.dumps({**pickle.loads(self.p.read_bytes()), **kw}))

    def test_changed_code_or_old_state_is_ignored(self):
        for kw in ({"code": "别的版本"}, {"at": time.time() - ws.MAX_AGE - 5}, {"at": time.time() + 999}):
            bg._cache["/x"] = "rec"
            ms._SESSION_CACHE = (0, [])
            self.edit(**kw)
            self.assertFalse(self.load(), kw)
            self.assertEqual((bg._cache, ms._SESSION_CACHE), ({}, None), kw)

    def test_writable_by_others_symlink_or_garbage_is_ignored(self):
        ws.dump(ms)
        self.p.chmod(0o666)
        with mock.patch.object(ws.pickle, "loads", side_effect=AssertionError("不该解")):
            self.assertFalse(self.load())
            real = self.p.with_name("real")
            self.p.chmod(0o600), self.p.rename(real), self.p.symlink_to(real)
            self.assertFalse(self.load())
        self.p.unlink()
        self.p.write_bytes(b"junk"), self.p.chmod(0o600)
        self.assertFalse(self.load())

    def test_every_listed_cache_exists(self):
        ws.dump(ms)
        self.assertEqual(len(pickle.loads(self.p.read_bytes())["caches"]), len(ws._all_caches()))


class RestartWarm(unittest.TestCase):
    def test_failure_or_timeout_never_stops_restart(self):
        for effect in (OSError("没了"), subprocess.TimeoutExpired("x", 1),
                       [subprocess.CompletedProcess([], 1, "", "坏了")]):
            with mock.patch.object(restart_mirror.subprocess, "run", side_effect=effect), \
                    mock.patch.object(restart_mirror, "note"), mock.patch("builtins.print") as out:
                restart_mirror.warm()
            self.assertIn("照常重启", out.call_args[0][0])

    def test_warm_runs_before_the_old_service_is_killed(self):
        order = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(restart_mirror, "repo_root", return_value=Path(d)), \
                mock.patch.object(restart_mirror, "warm", lambda: order.append("预读")), \
                mock.patch.object(restart_mirror, "service_pid", side_effect=[1, 1, 2]), \
                mock.patch.object(restart_mirror, "running_seconds", return_value=999), \
                mock.patch.object(restart_mirror, "healthy", return_value=True), mock.patch("builtins.print"), \
                mock.patch.object(restart_mirror.subprocess, "run", lambda *a, **k: order.append("重启") or subprocess.CompletedProcess(a, 0, "", "")):
            self.assertEqual(restart_mirror.main([]), 0)
        self.assertEqual(order, ["预读", "重启"])


class AuthorIndex(unittest.TestCase):
    def test_concurrent_lookups_list_the_tree_once(self):
        calls, gate = [], threading.Event()

        def slow(pattern):
            calls.append(pattern)
            gate.wait(5)
            return ["/r/p/s1.jsonl"]
        with mock.patch.object(authors, "_INDEX", {}), mock.patch.object(authors.glob, "glob", slow):
            ts = [threading.Thread(target=authors._transcript, args=({"sid": f"miss{i}", "agent": "claude"},), daemon=True) for i in range(6)]
            [t.start() for t in ts]
            time.sleep(.1)
            gate.set()
            [t.join(5) for t in ts]
        self.assertEqual(len(calls), 1)

    def test_still_runs_as_isolated_script(self):
        run = subprocess.run([sys.executable, "-I", authors.__file__], input="[]", capture_output=True, text=True, timeout=60)
        self.assertEqual((run.returncode, run.stderr), (0, ""))


class Queue(unittest.TestCase):
    def test_reconnect_burst_fits_in_queue(self):
        self.assertGreaterEqual(srv.Server.request_queue_size, 64)


if __name__ == "__main__":
    unittest.main()
