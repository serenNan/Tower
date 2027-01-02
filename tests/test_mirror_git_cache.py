"""Git stale refresh：用事件确认不等待后台，不靠耗时阈值。"""
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.git_changes import mirror_git as git



class GitCacheTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(git, '_C', {}))
        self.enterContext(mock.patch.object(git, '_LOCKS', {}))
        self.enterContext(mock.patch.object(git, '_REFRESHING', set()))
        self.enterContext(mock.patch.object(git, '_cwd', side_effect=lambda p: p))
        self.clock = self.enterContext(mock.patch.object(git.time, 'monotonic', return_value=100))

    def blocked_read(self, result):
        started, release, done = threading.Event(), threading.Event(), threading.Event()
        def read(cwd):
            started.set()
            try:
                if not release.wait(3):
                    raise TimeoutError('test release missing')
                return result
            finally:
                done.set()
        return read, started, release, done

    def test_stale_returns_before_refresh_and_one_query_per_cwd(self):
        old, new = {'branch': 'old'}, {'branch': 'new'}
        git._C['repo'] = (80, old)
        read, started, release, done = self.blocked_read(new)
        # Executor calls also expose the old implementation blocking on _read.
        with mock.patch.object(git, '_read', side_effect=read) as build, ThreadPoolExecutor(4) as pool:
            try:
                first = pool.submit(git.info, 'repo')
                self.assertTrue(started.wait(1))
                self.assertIs(first.result(timeout=0.5), old)
                rest = [pool.submit(git.info, 'repo') for _ in range(3)]
                self.assertTrue(all(f.result(timeout=0.5) is old for f in rest))
                self.assertEqual(build.call_count, 1)
            finally:
                release.set()
                self.assertTrue(done.wait(1))
        # Join only our refresh via a helper completion hook, not unrelated threads.
        with git._LOCKS['repo']:
            pass
        self.assertIs(git.info('repo'), new)
        self.assertEqual(build.call_count, 1)

    def test_first_read_is_synchronous_and_shared(self):
        read, started, release, done = self.blocked_read({'branch': 'first'})
        with mock.patch.object(git, '_read', side_effect=read) as build, ThreadPoolExecutor(2) as pool:
            try:
                first = pool.submit(git.info, 'repo')
                self.assertTrue(started.wait(1))
                second = pool.submit(git.info, 'repo')
                self.assertFalse(first.done())
            finally:
                release.set()
            self.assertEqual(first.result(timeout=1), {'branch': 'first'})
            self.assertEqual(second.result(timeout=1), {'branch': 'first'})
            self.assertEqual(build.call_count, 1)

    def test_other_cwd_does_not_wait_for_cold_read(self):
        read, started, release, done = self.blocked_read('slow')
        with mock.patch.object(git, '_read', side_effect=lambda cwd: read(cwd) if cwd == 'slow' else 'fast'), ThreadPoolExecutor(2) as pool:
            try:
                slow = pool.submit(git.info, 'slow')
                self.assertTrue(started.wait(1))
                self.assertEqual(pool.submit(git.info, 'fast').result(timeout=0.5), 'fast')
            finally:
                release.set()
            self.assertEqual(slow.result(timeout=1), 'slow')

    def test_none_and_exception_are_cached_and_recover_after_ttl(self):
        for error in (None, RuntimeError('git failed')):
            with self.subTest(error=error):
                git._C.clear()
                self.clock.return_value = 100
                with mock.patch.object(git, '_read', side_effect=[error, {'branch': 'recovered'}]) as build:
                    self.assertIsNone(git.info('repo'))
                    self.assertIsNone(git.info('repo'))
                    self.assertEqual(build.call_count, 1)
                    self.clock.return_value = 110
                    with mock.patch.object(git.threading, 'Thread') as thread:
                        self.assertIsNone(git.info('repo'))
                        target = thread.call_args.kwargs['target']
                        target(*thread.call_args.kwargs.get('args', ()))
                    self.assertEqual(git.info('repo'), {'branch': 'recovered'})
                    self.assertEqual(build.call_count, 2)

    def test_refresh_exception_clears_inflight_and_can_retry(self):
        git._C['repo'] = (80, 'old')
        with mock.patch.object(git, '_read', side_effect=[RuntimeError('fail'), 'new']) as build, \
                mock.patch.object(git.threading, 'Thread') as thread:
            for now, expected in ((100, 'old'), (110, None)):
                self.clock.return_value = now
                self.assertEqual(git.info('repo'), expected)
                target = thread.call_args.kwargs['target']
                target(*thread.call_args.kwargs.get('args', ()))
            self.assertEqual(git.info('repo'), 'new')
            self.assertEqual(build.call_count, 2)


class BoundedCachesTest(unittest.TestCase):
    def test_p10_path_cache_is_lru_for_both_readers(self):
        import json
        import tempfile
        for reader in (git._cwd, git.evidence):
            with self.subTest(reader=reader.__name__), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(git, '_PATHS', {}):
                paths = []
                for i in range(258):
                    p = Path(tmp) / ('%d.jsonl' % i)
                    p.write_text(json.dumps({'cwd': '/repo'}))
                    paths.append(str(p))
                for path in paths[:256]:
                    reader(path)
                reader(paths[0])
                reader(paths[256])
                reader(paths[257])
                self.assertLessEqual(len(git._PATHS), 256)
                self.assertIn(paths[0], git._PATHS)
                self.assertNotIn(paths[1], git._PATHS)

    def test_p10_lock_cache_keeps_held_lock_and_is_lru(self):
        with mock.patch.object(git, '_LOCKS', {}), mock.patch.object(git, '_C', {}), \
                mock.patch.object(git, '_REFRESHING', set()), mock.patch.object(git, '_read', return_value=None):
            for i in range(256):
                git.info(None, wt=str(i))
            held = git._LOCKS['0']
            held.acquire()
            try:
                git.info(None, wt='1')  # 最近使用，不能淘汰
                git.info(None, wt='256')
                self.assertIs(git._LOCKS.get('0'), held)
                self.assertIn('1', git._LOCKS)
                self.assertNotIn('2', git._LOCKS)
                self.assertLessEqual(len(git._LOCKS), 256)
            finally:
                held.release()
