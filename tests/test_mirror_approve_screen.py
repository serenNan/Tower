"""mirror_approve.read_screen 的兼容扩展单测：旧默认合同不变，新 binding 键/短超时/失效隔离。

herdr 一律 mock，不读真终端。
"""
import subprocess
import sys
import unittest
from collections import OrderedDict
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.core.mirror_approve as ap  # noqa: E402


def ok(text):
    return subprocess.CompletedProcess(["herdr"], 0, stdout=text, stderr="")


def bad():
    return subprocess.CompletedProcess(["herdr"], 1, stdout="", stderr="x")


class TestReadScreenCompat(unittest.TestCase):
    def setUp(self):
        self.cache = OrderedDict()
        self.enterContext(mock.patch.object(ap, "_screen_cache", self.cache))

    def test_default_contract_unchanged(self):
        with mock.patch.object(ap.subprocess, "run", return_value=ok("屏")) as run:
            self.assertEqual(ap.read_screen("p"), "屏")
            run.assert_called_once_with(["herdr", "pane", "read", "p", "--source", "visible"],
                                        capture_output=True, text=True, timeout=10)
            ap.read_screen("p")  # 默认 fresh：不命中缓存，再读
            self.assertEqual(run.call_count, 2)
            ap.read_screen("p", cached=True)  # 旧缓存键还是裸 pane id
            self.assertEqual(run.call_count, 2)
        self.assertEqual(list(self.cache), ["p"])

    def test_short_timeout(self):
        with mock.patch.object(ap.subprocess, "run", return_value=ok("屏")) as run:
            ap.read_screen("p", timeout=1.5)
            self.assertEqual(run.call_args.kwargs["timeout"], 1.5)

    def test_timeout_returns_none_and_caches_miss(self):
        with mock.patch.object(ap.subprocess, "run", side_effect=subprocess.TimeoutExpired("herdr", 1.5)):
            self.assertIsNone(ap.read_screen("p", timeout=1.5))

    def test_binding_key_isolated(self):
        with mock.patch.object(ap.subprocess, "run", side_effect=[ok("a"), ok("b")]) as run:
            self.assertEqual(ap.read_screen("p", cached=True, binding=("s1", "t1")), "a")
            self.assertEqual(ap.read_screen("p", cached=True, binding=("s2", "t1")), "b")
            self.assertEqual(run.call_count, 2)
            self.assertIn(("p", ("s1", "t1")), self.cache)
            self.assertIn(("p", ("s2", "t1")), self.cache)

    def test_invalidate_clears_plain_and_binding_keys(self):
        with mock.patch.object(ap.subprocess, "run", return_value=ok("屏")):
            ap.read_screen("p")
            ap.read_screen("p", binding=("s1", "t1"))
            ap.read_screen("q", binding=("s1", "t1"))
        ap.invalidate_screen("p")
        self.assertNotIn("p", self.cache)
        self.assertNotIn(("p", ("s1", "t1")), self.cache)
        self.assertIn(("q", ("s1", "t1")), self.cache)

    def test_binding_cache_shares_limit(self):
        with mock.patch.object(ap, "SCREEN_LIMIT", 2), mock.patch.object(ap, "SCREEN_TTL", 5), \
                mock.patch.object(ap.subprocess, "run", return_value=ok("屏")):
            for i in range(4):
                ap.read_screen("p", binding=("s%d" % i, "t"))
        self.assertLessEqual(len(self.cache), 2)

    def test_binding_failure_not_cached_as_hit(self):
        with mock.patch.object(ap.subprocess, "run", return_value=bad()):
            self.assertIsNone(ap.read_screen("p", binding=("s1", "t1")))
        with mock.patch.object(ap.subprocess, "run", return_value=ok("好")) as run:
            self.assertEqual(ap.read_screen("p", binding=("s1", "t1")), "好")
            self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
