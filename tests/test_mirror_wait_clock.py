"""长轮询的受控时钟：只替换目标模块的 time 引用，不影响 HTTP 服务线程的真实时钟。"""
import contextlib, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_wait as wait


class Clock:
    def __init__(self, wall=6000):
        self.wall, self.now, self.sleeps, self.pending = wall, 0.0, [], []

    def time(self):
        return self.wall + self.now

    def monotonic(self):
        return self.now

    def call_later(self, secs, fn):
        self.pending.append((self.now + secs, fn))

    def sleep(self, secs):
        assert secs >= 0
        self.sleeps.append(secs)
        self.now += secs
        due = [x for x in self.pending if x[0] <= self.now]
        self.pending = [x for x in self.pending if x[0] > self.now]
        for _, fn in due:
            fn()

    @contextlib.contextmanager
    def patch(self, *modules):
        with contextlib.ExitStack() as stack:
            for module in modules:
                stack.enter_context(mock.patch.object(module, "time", self))
            yield self


class TestTimeBuckets(unittest.TestCase):
    def test_chat_and_agent_tokens_wake_at_30_second_boundary(self):
        for aid in (None, "a1b2c3d4e5"):
            with self.subTest(aid=aid), Clock(29.75).patch(wait) as clock, \
                    mock.patch.object(wait, "transcript_path", return_value=None):
                tok = lambda: wait.token({}, "fixed", aid)
                before = tok()
                wait.hold("bucket-test", before, 1, tok, step=0.25)
                self.assertEqual(clock.monotonic(), 0.25)
                self.assertNotEqual(before, tok())  # 文件没变，时间桶仍会正常唤醒
