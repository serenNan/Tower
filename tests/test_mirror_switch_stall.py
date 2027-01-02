"""切会话偶发几秒停顿：发现不堵读旧快照的请求、重扫目录合并成一次、记录长大只读新增。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms
import tower_app.features.web.chat.mirror_crons as crons
import tower_plugins.ai_codex.lineage as lin
import tower_app.features.web.core.mirror_follow as follow
import tower_app.features.web.core.mirror_locate as loc
import tower_app.features.web.home.line_bg as bg

WAIT = 5


class DiscoverNotBlocking(unittest.TestCase):
    def setUp(self):
        self.gate, self.entered, self.calls = threading.Event(), threading.Event(), 0
        self.addCleanup(self.gate.set)
        self.enterContext(mock.patch.object(ms, "_SESSION_CACHE", (time.monotonic() - 60, [("旧", [])])))
        self.enterContext(mock.patch.object(ms, "_SESSION_REFRESHING", True))  # 不另起后台刷新
        self.enterContext(mock.patch.object(ms, "_overlay_titles", lambda g: None))

        def slow():
            self.calls += 1
            self.entered.set()
            self.gate.wait(WAIT)
            return [("新", [])]
        self.enterContext(mock.patch.object(ms, "_sessions", slow))

    def spawn(self, out, **kw):
        t = threading.Thread(target=lambda: out.append(ms.sessions(**kw)), daemon=True)
        t.start()
        return t

    def test_stale_reader_returns_while_discovery_is_stuck(self):
        slow, fast = [], []
        first = self.spawn(slow)
        self.assertTrue(self.entered.wait(WAIT))
        self.spawn(fast, stale_ok=True).join(1)
        self.assertEqual(fast, [[("旧", [])]])  # 以前这里要一直等到发现结束
        self.assertEqual(slow, [])
        self.gate.set()
        first.join(WAIT)

    def test_waiting_readers_share_one_discovery_but_force_runs_its_own(self):
        out = []
        ts = [self.spawn(out)]
        self.assertTrue(self.entered.wait(WAIT))
        ts += [self.spawn(out) for _ in range(4)]
        time.sleep(.1)
        self.gate.set()
        [t.join(WAIT) for t in ts]
        self.assertEqual(out, [[("新", [])]] * 5)
        self.assertEqual(self.calls, 1)
        ms.sessions(force=True)
        self.assertEqual(self.calls, 2)


    def test_background_refresh_skips_when_someone_is_discovering(self):
        first = self.spawn([])
        self.assertTrue(self.entered.wait(WAIT))
        t = threading.Thread(target=ms._refresh_sessions_bg, daemon=True)
        t.start()
        t.join(1)
        self.assertEqual((t.is_alive(), self.calls, ms._SESSION_REFRESHING), (False, 1, False))
        self.gate.set()
        first.join(WAIT)  # 不等它写完缓存，会把「新快照」漏进下一个用例


class LocateSingleFlight(unittest.TestCase):
    def setUp(self):
        self.d = self.enterContext(tempfile.TemporaryDirectory())
        self.f = os.path.join(self.d, "a.jsonl")
        Path(self.f).write_text("{}\n")
        self.pane = {"agent": "claude", "sid": "s1"}
        for name in ("_TP", "_FLIGHT"):
            self.enterContext(mock.patch.object(loc, name, {}))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TRANSCRIPT_TTL": "0"}))
        self.calls, self.gate, self.entered = 0, threading.Event(), threading.Event()
        self.addCleanup(self.gate.set)

    def find(self, pane):
        self.calls += 1
        self.entered.set()
        self.gate.wait(WAIT)
        return self.f

    def run_many(self, n):
        out = []
        ts = [threading.Thread(target=lambda: out.append(loc.transcript_path(self.pane)), daemon=True) for _ in range(n)]
        ts[0].start()
        self.assertTrue(self.entered.wait(WAIT))
        [t.start() for t in ts[1:]]
        return ts, out

    def test_expired_entry_is_rescanned_once_and_others_use_old_path(self):
        with mock.patch.object(loc, "find", lambda pane: self.f):
            loc.transcript_path(self.pane)
        with mock.patch.object(loc, "find", self.find):
            ts, out = self.run_many(8)
            [t.join(1) for t in ts[1:]]
            self.assertEqual(out, [self.f] * 7)
            self.gate.set()
            ts[0].join(WAIT)
        self.assertEqual(self.calls, 1)

    def test_first_lookup_is_shared(self):
        with mock.patch.object(loc, "find", self.find):
            ts, out = self.run_many(8)
            time.sleep(.1)
            self.gate.set()
            [t.join(WAIT) for t in ts]
        self.assertEqual((out, self.calls), ([self.f] * 8, 1))


class CodexDirCache(unittest.TestCase):
    def test_unchanged_dirs_are_not_relisted_and_new_file_is_seen(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(lin, "_DIRS", {}):
            day = Path(root, "2026", "12", "16")
            day.mkdir(parents=True)
            a = day / "rollout-2026-12-16T01-00-00-sid-1.jsonl"
            a.write_text("")
            (day / "rollout-2026-12-16T01-00-00-sid-10.jsonl").write_text("")  # 前缀相似，不算
            for d in (day, day.parent, day.parent.parent, Path(root)):
                os.utime(d, (1e9, 1e9))
            self.assertEqual(lin.candidates(root, "sid-1"), [str(a)])
            with mock.patch.object(lin.os, "listdir", side_effect=AssertionError("没变还在重列")):
                self.assertEqual(lin.candidates(root, "sid-1"), [str(a)])
            b = day / "rollout-2026-12-16T02-00-00-sid-1_fork.jsonl"
            b.write_text("")
            self.assertEqual(sorted(lin.candidates(root, "sid-1")), sorted([str(a), str(b)]))

    def test_recently_changed_dir_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(lin, "_DIRS", {}):
            lin._names(root)
            self.assertEqual(lin._DIRS, {})


def _count(state, rows):
    for r in rows:
        state["n"] += 1
        state["bytes"] += len(r)


class Follow(unittest.TestCase):
    def setUp(self):
        self.p = Path(self.enterContext(tempfile.TemporaryDirectory()), "t.jsonl")
        self.fed = 0

    def go(self, prev):
        def feed(state, rows):
            def tap():
                for r in rows:
                    self.fed += len(r)
                    yield r
            _count(state, tap())
        self.fed = 0
        return follow.advance(str(self.p), prev, lambda: {"n": 0, "bytes": 0}, feed)

    def test_append_reads_only_new_bytes_and_old_result_is_untouched(self):
        self.p.write_bytes(b"x" * 99 + b"\n" + b"y" * 99 + b"\n")
        one = self.go(None)
        with self.p.open("ab") as f:
            f.write(b"new\n")
        two = self.go(one)
        self.assertEqual((self.fed, two.view["n"], one.view["n"]), (4, 3, 2))

    def test_unfinished_last_line_is_counted_then_reread_whole(self):
        self.p.write_bytes(b"a\nhal")
        one = self.go(None)
        self.assertEqual((one.view["n"], one.off), (2, 2))
        self.p.write_bytes(b"a\nhalf\n")
        two = self.go(one)
        self.assertEqual((two.view["n"], two.view["bytes"]), (2, 7))

    def test_rewrite_truncate_and_replace_start_over(self):
        self.p.write_bytes(b"a\nb\n")
        one = self.go(None)
        for data in (b"c\nd\ne\n", b"z\n", b"q\nb\n"):  # 变大但内容变了 / 变短 / 等长改写
            self.p.write_bytes(data)
            os.utime(self.p, ns=(1, hash(data) % 10**15))
            self.assertEqual(self.go(one).view["n"], data.count(b"\n"), data)


class BigTranscriptGrowth(unittest.TestCase):
    """会话每写一行，定时任务区和后台任务扫描都不许整份重读。"""
    def setUp(self):
        self.p = Path(self.enterContext(tempfile.TemporaryDirectory()), "t.jsonl")
        self.p.write_text("".join(json.dumps({"type": "user", "pad": "x" * 500}) + "\n" for _ in range(2000)))
        for c in (crons._CACHE, bg._cache):
            c.clear()
            self.addCleanup(c.clear)

    def add(self, *rows):
        with self.p.open("a") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)

    def read_bytes(self, fn):
        real, n = follow.open if hasattr(follow, "open") else open, [0]

        class Tap:
            def __init__(self, f): self.f = f
            def __enter__(self): return self
            def __exit__(self, *a): self.f.close()
            def __iter__(self):
                for r in self.f:
                    n[0] += len(r)
                    yield r
            def __getattr__(self, k): return getattr(self.f, k)
        with mock.patch("builtins.open", lambda *a, **k: Tap(real(*a, **k))):
            out = fn()
        return out, n[0]

    def test_crons_create_result_split_across_reads_then_cancel(self):
        go = lambda: [x["id"] for x in crons.collect(str(self.p))]
        self.assertEqual(self.read_bytes(go)[0], [])
        self.add({"message": {"content": [{"type": "tool_use", "name": "CronCreate", "id": "t1", "input": {"cron": "0 9 * * *", "prompt": "看", "recurring": True}}]}})
        self.assertEqual(go(), [])
        self.add({"message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "Scheduled recurring job abcd1234"}]}})
        ids, n = self.read_bytes(go)
        self.assertEqual(ids, ["abcd1234"])
        self.assertLess(n, 2000)  # 整份约 1MB
        self.add({"message": {"content": [{"type": "tool_use", "name": "CronDelete", "id": "t2", "input": {"id": "abcd1234"}}]}},
                 {"message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "Cancelled job abcd1234"}]}})
        self.assertEqual(go(), [])

    def test_background_scan_start_and_finish_across_reads(self):
        pane = {"agent": "claude", "sid": "s"}
        with mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path", lambda p: str(self.p)):
            go = lambda: bg.pending(pane)
            go()
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.add({"type": "user", "timestamp": stamp, "message": {"content": [
                {"type": "tool_result", "content": "Command running in background with ID: b1. Output"}]}})
            out, n = self.read_bytes(go)
            self.assertEqual(out.get("shells"), 1)
            self.assertLess(n, 2000)
            self.add({"type": "user", "timestamp": stamp, "message": {
                "content": "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>"}})
            self.assertFalse(go().get("shells"))


if __name__ == "__main__":
    unittest.main()
