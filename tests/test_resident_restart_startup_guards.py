"""prompt 恢复期的身份与就绪护栏；复用现有黑盒 FakeSystem。"""
import unittest

from tests.test_resident_restart_startup import COMMAND, FakeSystem, screen


class HookFake(FakeSystem):
    """在第 N 次 agent get 前改底层状态，模拟读取间身份/就绪变化。"""

    def __init__(self, hook_get, hook, **options):
        super().__init__(**options)
        self.hook_get, self.hook = hook_get, hook

    def call(self, *args):
        if args[:2] != ("agent", "get"):
            return super().call(*args)
        self.gets += 1
        if self.gets == self.hook_get:
            self.hook(self)
        return {"agent": {
            "name": self.name, "agent": "claude", "pane_id": self.pane,
            "cwd": "/repo", "agent_session": {"value": self.session},
            "agent_status": self.status, "interactive_ready": self.ready}}


def swap_session(fake):
    fake.session = "sid-2"


def swap_pane(fake):
    fake.pane = "w9:p40"


def become_unknown(fake):
    fake.status, fake.ready = "unknown", True


def become_not_ready(fake):
    fake.status, fake.ready = "idle", False


class PromptIdentityGuardTests(unittest.TestCase):
    def test_blocked_race_with_new_session_or_pane_never_retries(self):
        for field, hook in (("session", swap_session), ("pane", swap_pane)):
            with self.subTest(field=field):
                fake = HookFake(2, hook, status="idle", fail_prompt=True)
                with self.assertRaises(ValueError):
                    fake.system.prompt(fake.name, "原文")
                self.assertEqual((fake.prompts, fake.keys), (1, []))


class PromptReadyGuardTests(unittest.TestCase):
    def test_state_change_after_ready_never_sends_takeover_text(self):
        for label, hook in (("unknown", become_unknown),
                            ("not-ready", become_not_ready)):
            with self.subTest(label=label):
                fake = HookFake(8, hook)
                with self.assertRaisesRegex(ValueError, "未发送提示"):
                    fake.system.prompt(fake.name, "接管文本")
                self.assertEqual(fake.prompts, 0)
                self.assertEqual(fake.keys, ["down", "down", "Enter"])


class LagFake(FakeSystem):
    """指定读次数返回导航前的旧渲染，模拟 send-keys 后的渲染延迟。"""

    def __init__(self, stale_reads, **options):
        super().__init__(**options)
        self.stale_reads = set(stale_reads)

    def read(self, pane):
        self.reads += 1
        if self.reads in self.stale_reads:
            return screen(1)
        if self.screen_text is not None:
            return self.screen_text
        return self.screen_prefix + screen(self.selected)


class NavigationLagTests(unittest.TestCase):
    def test_stale_selection_is_polled_until_not_now(self):
        fake = LagFake(stale_reads={2})
        fake.system.start(COMMAND)
        self.assertEqual(fake.keys, ["down", "down", "Enter"])
        self.assertGreaterEqual(fake.reads, 3)

    def test_never_updated_selection_times_out_without_enter(self):
        fake = LagFake(stale_reads=set(range(2, 20)))
        with self.assertRaisesRegex(ValueError, "start 失败"):
            fake.system.start(COMMAND)
        self.assertEqual(fake.keys, ["down", "down"])
        self.assertGreaterEqual(fake.now, 2)

if __name__ == "__main__":
    unittest.main()
