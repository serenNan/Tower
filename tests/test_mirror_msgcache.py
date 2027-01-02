"""同版本同参数并发解析合并；不同参数/版本继续独立构建。"""
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_msgcache as mc


class MessageCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / 'transcript.jsonl'
        self.path.write_text('first')
        self.enterContext(mock.patch.object(mc, '_MC', {}))
        self.enterContext(mock.patch.object(mc, '_INFLIGHT', {}, create=True))

    def concurrent_result(self, result):
        started, release, waiting = threading.Event(), threading.Event(), threading.Event()
        from concurrent.futures import Future
        class TrackedFuture(Future):
            def result(self, *a, **kw):
                waiting.set()
                return super().result(*a, **kw)
        def build():
            started.set()
            if not release.wait(3):
                raise TimeoutError('test release missing')
            if isinstance(result, Exception):
                raise result
            return result
        build = mock.Mock(side_effect=build)
        with mock.patch.object(mc, 'Future', TrackedFuture, create=True), ThreadPoolExecutor(2) as pool:
            try:
                first = pool.submit(mc.get, self.path, (80, False), build)
                self.assertTrue(started.wait(1))
                second = pool.submit(mc.get, self.path, (80, False), build)
                self.assertTrue(waiting.wait(1), 'second caller did not join inflight build')
                self.assertEqual(build.call_count, 1)
            finally:
                release.set()
            if isinstance(result, Exception):
                for f in (first, second):
                    with self.assertRaisesRegex(ValueError, 'failed'):
                        f.result(timeout=1)
            else:
                self.assertIs(first.result(timeout=1), result)
                self.assertIs(second.result(timeout=1), result)
        self.assertFalse(mc._INFLIGHT)
        return build

    def test_same_key_builds_once(self):
        result = [('ai', '', 'hello')]
        self.concurrent_result(result)
        again = mock.Mock(side_effect=AssertionError('cached result rebuilt'))
        self.assertIs(mc.get(self.path, (80, False), again), result)

    def test_none_releases_waiters_and_next_call_retries(self):
        self.concurrent_result(None)
        self.assertEqual(mc.get(self.path, (80, False), lambda: ['retry']), ['retry'])

    def test_exception_releases_waiters_and_next_call_retries(self):
        self.concurrent_result(ValueError('failed'))
        self.assertEqual(mc.get(self.path, (80, False), lambda: ['retry']), ['retry'])

    def test_arguments_and_new_file_version_build_independently(self):
        started, release = threading.Event(), threading.Event()
        def build():
            started.set()
            if not release.wait(3):
                raise TimeoutError('test release missing')
            return ['old']
        with ThreadPoolExecutor(2) as pool:
            try:
                old = pool.submit(mc.get, self.path, (80, False), build)
                self.assertTrue(started.wait(1))
                self.assertEqual(pool.submit(mc.get, self.path, (80, True), lambda: ['side']).result(timeout=0.5), ['side'])
                self.path.write_text('second version')
                self.assertEqual(pool.submit(mc.get, self.path, (80, False), lambda: ['new']).result(timeout=0.5), ['new'])
            finally:
                release.set()
            self.assertEqual(old.result(timeout=1), ['old'])
        # Older completion must never be returned for the newer stat key.
        self.assertEqual(mc.get(self.path, (80, False), lambda: ['new']), ['new'])

    def test_metadata_and_arguments_in_key_and_capacity_24(self):
        calls = mock.Mock(side_effect=lambda: [object()])
        first = mc.get(self.path, (1,), calls)
        self.assertIs(mc.get(self.path, (1,), calls), first)
        self.assertIsNot(mc.get(self.path, (2,), calls), first)
        st = self.path.stat()
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 1000000))
        self.assertIsNot(mc.get(self.path, (1,), calls), first)
        self.path.write_text('different size')
        self.assertIsNot(mc.get(self.path, (1,), calls), first)
        self.assertEqual(calls.call_count, 4)
        for i in range(30):
            mc.get(self.path, (i,), calls)
        self.assertEqual(len(mc._MC), 24)
