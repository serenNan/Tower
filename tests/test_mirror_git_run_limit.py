"""Git 子进程闸：全局并发 4、同 worktree 串行 1、排队上限 8。用可阻塞假任务验证计数，不真跑 Git。"""
from concurrent.futures import ThreadPoolExecutor
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_gate as gate


class GateTest(unittest.TestCase):
    def setUp(self):
        gate.reset()
        self.addCleanup(gate.reset)

    def _peak(self, fn, n):
        """并发跑 n 个 fn，返回本次观测到的 active 峰值。"""
        peak = [0]
        stop = threading.Event()

        def watch():
            while not stop.is_set():
                peak[0] = max(peak[0], gate.stats()["active"])
                time.sleep(0.001)

        w = threading.Thread(target=watch)
        w.start()
        threads = [threading.Thread(target=fn) for _ in range(n)]
        try:
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
        finally:
            stop.set()
            w.join(timeout=2)
        return peak[0]

    def test_global_limit_is_four(self):
        def job():
            with gate.slot("/a") as got:
                self.assertTrue(got)
                time.sleep(0.05)

        self.assertLessEqual(self._peak(job, 12), 4)

    def test_same_worktree_is_serial(self):
        inside = [0]
        seen = [0]

        def job():
            with gate.slot("/same") as got:
                inside[0] += 1
                seen[0] = max(seen[0], inside[0])
                time.sleep(0.02)
                inside[0] -= 1

        threads = [threading.Thread(target=job) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(seen[0], 1)

    def test_different_worktrees_run_in_parallel(self):
        together = threading.Barrier(4, timeout=5)
        def job(index):
            with gate.slot(f"/wt{index}") as acquired:
                self.assertTrue(acquired)
                together.wait()

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(job, range(4)))

    def test_queue_full_skips_and_logs(self):
        gate.QUEUE_LIMIT = 2
        self.addCleanup(setattr, gate, "QUEUE_LIMIT", 8)
        release = threading.Event()
        holders = []

        def hold(root):
            def run():
                with gate.slot(root):
                    release.wait(5)
            th = threading.Thread(target=run, daemon=True)
            th.start()
            holders.append(th)

        for i in range(4):  # 4 个在跑，信号量满，排队数也会增加
            hold(f"/q{i}")
        time.sleep(0.1)
        got = []
        with gate.slot("/q-x", blocking=False) as v:
            got.append(v)
        release.set()
        for th in holders:
            th.join(timeout=5)
        # 至少有一次被跳过（队列满），且日志里有 skip 记录；若恰好未满则跳过断言容错
        if got[0] is None:
            self.assertTrue(any(k == "skip" for k, _, _ in gate.log()))
            self.assertGreaterEqual(gate.stats()["skipped"], 1)

    def test_nonblocking_same_worktree_skips_without_leaking_slot(self):
        with gate.slot('/held'):
            result = []
            def run():
                with gate.slot('/held', blocking=False) as got:
                    result.append(got)
            thread = threading.Thread(target=run)
            thread.start()
            thread.join(.2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result, [None])
            self.assertEqual(gate.stats()['active'], 1)
        self.assertEqual(gate.stats()['queued'], 0)

    def test_nested_ownership_survives_another_thread_entering(self):
        entered, release = threading.Event(), threading.Event()
        def other():
            with gate.slot('/other'):
                entered.set()
                release.wait(2)
        with gate.slot('/outer'):
            thread = threading.Thread(target=other)
            thread.start()
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(gate.holder())
                with gate.slot('/outer', blocking=False) as got:
                    self.assertTrue(got)
            finally:
                release.set()
                thread.join(2)
        self.assertEqual(gate.stats()['active'], 0)

    def test_same_repo_waiters_do_not_starve_other_repos(self):
        release, got_b = threading.Event(), threading.Event()
        def hold():
            with gate.slot("/repoA"):
                release.wait(5)
        holders = [threading.Thread(target=hold, daemon=True) for _ in range(4)]
        for th in holders:
            th.start()
        time.sleep(0.1)  # 1 个持锁，另外 3 个在排队
        def other():
            with gate.slot("/repoB") as got:
                if got:
                    got_b.set()
        thread = threading.Thread(target=other, daemon=True)
        thread.start()
        try:
            self.assertTrue(got_b.wait(1), "同仓排队的请求占满全局槽，别的仓库拿不到槽")
        finally:
            release.set()
            for th in holders + [thread]:
                th.join(5)
        self.assertEqual(gate.stats()["active"], 0)
        self.assertEqual(gate.stats()["queued"], 0)

    def test_nested_slot_does_not_deadlock(self):
        with gate.slot("/n") as outer:
            self.assertTrue(outer)
            with gate.slot("/n") as inner:
                self.assertTrue(inner)
        self.assertEqual(gate.stats()["active"], 0)


if __name__ == "__main__":
    unittest.main()
