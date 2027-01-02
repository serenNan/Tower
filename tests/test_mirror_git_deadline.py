"""静默假侧车与真实等待预算回归：失败时也释放进程与线程。"""
import json
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.git_changes.mirror_git_snapshot as snap
import tower_plugins.git_changes.mirror_git_sidecar as sidecar
from tower_plugins.git_changes import mirror_git_changes_api as api

import tower_plugins.git_changes.mirror_git_gate as gate
import tower_plugins.git_changes.mirror_git_resolve as res

PIDS = ['stall-unique', 'cwd-unique', 'cache-unique', 'lru-a', 'lru-b', 'lru-c', 'lru-d',
        'overflow', 'full-0', 'full-1', 'full-2', 'full-3']


class SidecarDeadlineTest(unittest.TestCase):
    def check_stall(self, script, specs):
        process = subprocess.Popen([sys.executable, '-c', script], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        with mock.patch.object(snap.subprocess, 'Popen', return_value=process):
            side = snap.Sidecar('.')
        self.addCleanup(side.close)
        result = []
        def run():
            try:
                side.query(specs)
            except OSError as exc:
                result.append(exc)
        with mock.patch.object(sidecar, 'IO_TIMEOUT', .1):
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            thread.join(.8)
            finished = not thread.is_alive()
            reaped = process.poll() is not None
            if not finished:
                process.kill()
                process.wait()
                thread.join(1)
        self.assertTrue(finished, '侧车 I/O 超时后必须自行退出')
        self.assertTrue(reaped, '超时侧车必须 kill+wait 回收')
        self.assertTrue(result)
        self.assertFalse(side.alive())

    def test_lock_wait_and_io_share_one_deadline(self):
        with mock.patch.object(sidecar, 'time') as clock, mock.patch.object(sidecar, 'select') as poll, \
                mock.patch.object(sidecar.subprocess, 'Popen'), mock.patch.object(sidecar, 'os') as system:
            side = sidecar.Sidecar('.')
            clock.monotonic.return_value = 100
            def acquire(timeout):
                self.assertEqual(timeout, sidecar.IO_TIMEOUT)
                clock.monotonic.return_value += .2
                return True
            side.lock = mock.Mock()
            side.lock.acquire.side_effect = acquire
            def write(descriptor, payload):
                clock.monotonic.return_value += .1
                return len(payload)
            system.write.side_effect = write
            poll.select.side_effect = [([], [side.p.stdin], []), ([], [], [])]
            with self.assertRaises(OSError):
                side.query(['HEAD'])
            side.lock.acquire.assert_called_once()
            system.write.assert_called_once()
            writing, reading = poll.select.call_args_list
            self.assertEqual(writing.args[1], [side.p.stdin])
            self.assertEqual(reading.args[0], [side.p.stdout])
            self.assertAlmostEqual(writing.args[3], sidecar.IO_TIMEOUT - .2)
            self.assertAlmostEqual(reading.args[3], sidecar.IO_TIMEOUT - .3)

    def test_silent_header(self):
        self.check_stall('import time; time.sleep(20)', ['HEAD'])

    def test_partial_body(self):
        self.check_stall("import os,time; os.write(1,b'abc blob 100\\npart'); time.sleep(20)", ['HEAD'])

    def test_missing_trailing_newline(self):
        self.check_stall("import os,time; os.write(1,b'abc blob 1\\nx'); time.sleep(20)", ['HEAD'])

    def test_stdin_backpressure(self):
        self.check_stall('import time; time.sleep(20)', ['x' * 1000000])


class RequestDeadlineTest(unittest.TestCase):
    def setUp(self):
        snap.clear()
        self.addCleanup(snap.clear)
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        self.enterContext(mock.patch.object(api, 'BUDGET_MS', 60))
        from tests import gitpanes
        gitpanes.install(self, {pid: '/repo' for pid in PIDS})
        self.enterContext(mock.patch.object(api, '_shared', return_value={'n': 1, 'panes': ['p']}))
        self.enterContext(mock.patch.object(api.up, 'attach'))

    def tearDown(self):
        self.release.set()
        with api._REQUEST_LOCK:
            pending = list(api._PENDING.values())
        for job in pending:
            self.assertTrue(job['done'].wait(2))

    def test_stalled_list_returns_within_budget(self):
        def stalled(*args, **kwargs):
            self.release.wait(1)
            return None, {}
        with mock.patch.object(snap, 'get', side_effect=stalled):
            started = time.monotonic()
            code, body, _, _ = api.get('stall-unique', None, None)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, .3)
        self.assertEqual(json.loads(body)['error_code'], 'timeout')

    def test_budget_includes_cwd_lookup(self):
        def stalled(*args, **kwargs):
            self.release.wait(1)
            return None, [], []
        with mock.patch.object(res.mirror_git, 'evidence', side_effect=stalled):
            started = time.monotonic()
            response = api.get('cwd-unique', None, None)
        self.assertLess(time.monotonic() - started, .3)
        self.assertEqual(json.loads(response[1])['error_code'], 'timeout')

    def test_timeout_returns_previous_response_without_mutating_it(self):
        from tests.test_mirror_git_changes_api import listed, META
        with mock.patch.object(snap, 'get', return_value=(listed('/repo'), dict(META))):
            first = api.get('cache-unique', None, None)
        def stalled(*args, **kwargs):
            self.release.wait(1)
            return None, {}
        with mock.patch.object(snap, 'get', side_effect=stalled):
            response = api.get('cache-unique', None, None)
            joined = api.get('cache-unique', None, None)
        body = json.loads(response[1])
        self.assertEqual(body['sig'], 's1')
        self.assertEqual(body['state'], 'stale')
        self.assertFalse(body['complete'])
        self.assertTrue(body['cache']['stale'])
        self.assertEqual(json.loads(joined[1])['error_code'], 'busy')
        self.assertEqual(json.loads(first[1])['state'], 'ok')

    def test_previous_response_cache_retains_recently_used_pane(self):
        from tests.test_mirror_git_changes_api import listed, META
        with mock.patch.object(api, '_PREVIOUS', {}), mock.patch.object(snap, 'LRU', 2), \
             mock.patch.object(snap, 'get', return_value=(listed('/repo'), dict(META))):
            for pid in ['lru-a', 'lru-b', 'lru-a', 'lru-c']:
                api.get(pid, None, None)
            self.assertEqual({k[0] for k in api._PREVIOUS}, {'lru-a', 'lru-c'})
            api._fallback('lru-a', '', time.perf_counter(), 'busy')
            api.get('lru-d', None, None)
            self.assertEqual({k[0] for k in api._PREVIOUS}, {'lru-a', 'lru-d'})

    def test_four_stalled_workers_do_not_queue_new_requests(self):
        entered = [threading.Event() for _ in range(4)]
        def stalled(pid, group, target, *a, **kw):
            entered[int(pid[-1])].set()
            self.release.wait(2)
            return 200, '{}', api.JSON_TYPE, {}
        threads = [threading.Thread(target=api.get, args=(f'full-{i}', None, None)) for i in range(4)]
        with mock.patch.object(api, '_get', side_effect=stalled):
            for thread in threads:
                thread.start()
            try:
                self.assertTrue(all(ev.wait(1) for ev in entered))
                # 不卡固定毫秒：4 个工人此刻都还卡着（release 没放），新请求能返回就说明没排队等它们
                box = []
                caller = threading.Thread(target=lambda: box.append(api.get('overflow', None, None)))
                caller.start()
                caller.join(1.5)  # 工人最长卡 2 秒，排队的话这里等不到
                self.assertFalse(caller.is_alive(), '满载时新请求在排队等工人')
                self.assertFalse(self.release.is_set())
                result = box[0]
                self.assertEqual(json.loads(result[1])['error_code'], 'busy')
                with api._REQUEST_LOCK:
                    self.assertEqual(len(api._PENDING), 4)
            finally:
                self.release.set()
                for thread in threads:
                    thread.join(2)


class NonblockingGateTest(unittest.TestCase):
    def test_full_global_gate_returns_immediately(self):
        release = threading.Event()
        entered = [threading.Event() for _ in range(4)]
        def holder(i):
            with gate.slot(str(i)):
                entered[i].set()
                release.wait(2)
        holders = [threading.Thread(target=holder, args=(i,)) for i in range(4)]
        for th in holders:
            th.start()
        self.assertTrue(all(ev.wait(1) for ev in entered))
        result = []
        def try_slot():
            with gate.slot('/new', blocking=False) as got:
                result.append(got)
        th = threading.Thread(target=try_slot)
        th.start()
        th.join(.2)
        finished = not th.is_alive()
        release.set()
        for worker in holders + [th]:
            worker.join(3)
        self.assertTrue(finished, 'blocking=False 不能等待信号量')
        self.assertEqual(result, [None])
        self.assertEqual(gate.stats()['active'], 0)


if __name__ == '__main__':
    unittest.main()
