"""常驻重启遇 mods 选择框时精确拒绝；所有 herdr 接口使用 mock。"""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import tower_app.features.sessions.resident.resident_restart_runtime as runtime
import tower_app.features.sessions.resident.resident_restart_startup as startup

PANE = "w9:p39"
COMMAND = ["herdr", "agent", "start", "deploy-desk", "--kind", "claude",
           "--pane", PANE, "--", "--model", "sonnet"]


def screen(selected=1):
    def mark(number):
        return "❯" if number == selected else " "

    return "\n".join([
        "│ Turn on the mods Claude writes in │",
        "│ this session? │",
        "│ They will load now and apply to this project. a mod is code ... │",
        f"│ {mark(1)} 1. How does this work? │",
        f"│ {mark(2)} 2. Turn them on │",
        f"│ {mark(3)} 3. Not now │",
        f"│ {mark(4)} 4. Type something. │",
        f"│ {mark(5)} 5. Chat about this │",
        "│ Enter to select · ↑/↓ to navigate · Esc to cancel │",
    ])


class FakeSystem:
    """真实 runtime.System，只替换 herdr 子进程与时钟。"""

    def __init__(self, selected=1, status="blocked", screen_text=None,
                 fail_start=True, fail_prompt=False, failure_status="blocked",
                 on_enter="idle", ready_after=None, prompt_error="blocked"):
        self.system = runtime.System(Path("/repo"))
        self.name, self.pane, self.session = "deploy-desk", PANE, "sid-1"
        self.selected, self.status, self.ready = selected, status, True
        self.screen_text = screen_text
        self.screen_prefix = ""
        self.fail_start, self.fail_prompt = fail_start, fail_prompt
        self.prompt_error = prompt_error
        self.failure_status = failure_status
        self.on_enter, self.ready_after = on_enter, ready_after
        self.session_after_down = self.pane_after_down = None
        self.status_after_down = self.status_on_read = None
        self.session_change_on_get = None
        self.starts = self.prompts = self.reads = self.gets = 0
        self.keys, self.prompt_texts, self.now = [], [], 0
        self.system.call = Mock(side_effect=self.call)
        self.system.read_pane = Mock(side_effect=self.read)
        self.system.monotonic = Mock(side_effect=lambda: self.now)
        self.system.sleep = Mock(side_effect=self.sleep)

    def call(self, *args):
        if args[:2] == ("agent", "start"):
            self.starts += 1
            if self.fail_start:
                self.status = self.failure_status
                raise ValueError("herdr agent start 失败（1）")
            return {}
        if args[:2] == ("agent", "get"):
            self.gets += 1
            if self.session_change_on_get == self.gets:
                self.session = "sid-2"
            return {"agent": {
                "name": self.name, "agent": "claude", "pane_id": self.pane,
                "cwd": "/repo", "agent_session": {"value": self.session},
                "agent_status": self.status, "interactive_ready": self.ready}}
        if args[:2] == ("agent", "send-keys"):
            self.press(args[3])
            return {}
        if args[:2] == ("agent", "prompt"):
            self.prompts += 1
            self.prompt_texts.append(args[3])
            if self.prompts == 1 and self.fail_prompt:
                self.status = "blocked"
                if self.prompt_error == "timeout":
                    raise TimeoutError("herdr 命令超时")
                if self.prompt_error == "generic":
                    raise ValueError("herdr agent prompt 失败（1）")
                raise runtime.HerdrError("herdr agent prompt 失败（1）",
                                         "agent_blocked")
            return {}
        raise AssertionError(f"意外调用 {args}")

    def press(self, key):
        self.keys.append(key)
        if key == "down":
            self.selected = min(5, self.selected + 1)
            self.session = self.session_after_down or self.session
            self.pane = self.pane_after_down or self.pane
            self.status = self.status_after_down or self.status
        elif key == "Enter":
            self.status = self.on_enter
            if self.ready_after is not None:
                self.ready = self.ready_after

    def read(self, pane):
        self.reads += 1
        if self.reads == 1 and self.status_on_read:
            self.status = self.status_on_read
        if self.screen_text is not None:
            return self.screen_text
        return self.screen_prefix + screen(self.selected)

    def sleep(self, seconds):
        self.now += seconds


class ModsRecoveryTests(unittest.TestCase):
    def test_new_footer_wording_is_recognized(self):
        """2.1.357 起选择题页脚改成小写、顺序也换了。"""
        old = "Enter to select · ↑/↓ to navigate · Esc to cancel"
        for selected in (1, 2, 3):
            text = FakeSystem(selected).read(PANE)
            self.assertIn(old, text)
            system = Mock(read_pane=Mock(return_value=text.replace(old, "↑/↓ to navigate · enter to select · esc to cancel")))
            self.assertEqual(startup.read_mods(system, PANE), {"selected": selected})

    def test_each_initial_selection_rejects_and_waits_ready(self):
        for selected, keys in ((1, ["down", "down", "Enter"]),
                               (2, ["down", "Enter"]), (3, ["Enter"])):
            with self.subTest(selected=selected):
                fake = FakeSystem(selected=selected)
                fake.system.start(COMMAND)
                self.assertEqual((fake.keys, fake.starts, fake.status),
                                 (keys, 1, "idle"))

    def test_prompt_blocked_by_same_dialog_retries_original_once(self):
        fake = FakeSystem(fail_prompt=True, status="idle")
        fake.system.prompt(fake.name, "原文")
        self.assertEqual(fake.prompt_texts, ["原文", "原文"])
        self.assertEqual(fake.keys, ["down", "down", "Enter"])

    def test_prompt_without_agent_blocked_code_is_never_retried(self):
        for prompt_error in ("timeout", "generic"):
            with self.subTest(error=prompt_error):
                fake = FakeSystem(fail_prompt=True, status="idle",
                                  prompt_error=prompt_error)
                with self.assertRaises((ValueError, TimeoutError)):
                    fake.system.prompt(fake.name, "原文")
                self.assertEqual(fake.prompts, 1)
                self.assertEqual(fake.keys, [])
                self.assertEqual(fake.reads, 0)

    def test_unknown_agent_with_mods_recovers_then_prompts_once(self):
        fake = FakeSystem(status="unknown")
        fake.system.prompt(fake.name, "原文")
        self.assertEqual((fake.prompts, fake.prompt_texts), (1, ["原文"]))
        self.assertEqual(fake.keys, ["down", "down", "Enter"])

    def test_unknown_agent_with_other_ui_never_sends_prompt(self):
        fake = FakeSystem(status="unknown",
                          screen_text="│ Allow this command? │\n❯ 1. Yes │")
        with self.assertRaisesRegex(ValueError, "未发送提示"):
            fake.system.prompt(fake.name, "原文")
        self.assertEqual(fake.prompts, 0)
        self.assertEqual(fake.keys, [])

    def test_identity_change_after_preflight_sends_no_keys_or_prompt(self):
        fake = FakeSystem(status="unknown")
        fake.session_change_on_get = 2
        with self.assertRaisesRegex(ValueError, "未发送提示"):
            fake.system.prompt(fake.name, "原文")
        self.assertEqual(fake.prompts, 0)
        self.assertEqual(fake.keys, [])

    def test_non_mods_or_ambiguous_screens_never_press_enter(self):
        cases = {
            "plain": "Turn on the mods Claude writes in this session?",
            "only-not-now": "│ Not now │\n"
                            "Enter to select · ↑/↓ to navigate · Esc to cancel │",
            "quoted-dup": screen() + "\n" + screen(),
            "input-marker": screen() + "\n❯ ",
            "fenced-before": "```\n" + screen(),
            "fenced-after": screen() + "\n```",
            "quoted": "> " + "\n> ".join(screen().splitlines()),
        }
        for label, text in cases.items():
            with self.subTest(label=label):
                fake = FakeSystem(screen_text=text)
                with self.assertRaisesRegex(ValueError, "start 失败"):
                    fake.system.start(COMMAND)
                self.assertEqual(fake.keys, [])
                self.assertEqual(fake.starts, 1)

    def test_history_above_or_old_closed_fence_does_not_block_recovery(self):
        cases = {
            "history": "❯ 上一轮用户消息\n❯ 另一条历史\n",
            "closed-fence": "```\nold code\n```\n",
        }
        for label, prefix in cases.items():
            with self.subTest(label=label):
                fake = FakeSystem()
                fake.screen_prefix = prefix
                fake.system.start(COMMAND)
                self.assertEqual(fake.keys, ["down", "down", "Enter"])

    def test_identity_change_or_bad_navigation_never_presses_enter(self):
        cases = {
            "session": {"session_after_down": "sid-2"},
            "pane": {"pane_after_down": "w9:p40"},
            "stuck": {"screen_text": screen(2)},
            "idle-after-down": {"status_after_down": "idle"},
            "working-after-down": {"status_after_down": "working"},
        }
        for label, options in cases.items():
            with self.subTest(label=label):
                fake = FakeSystem()
                for attribute, value in options.items():
                    setattr(fake, attribute, value)
                with self.assertRaisesRegex(ValueError, "start 失败"):
                    fake.system.start(COMMAND)
                self.assertNotIn("Enter", fake.keys)
                self.assertEqual(fake.starts, 1)

    def test_agent_leaving_blocked_before_navigation_sends_no_keys(self):
        fake = FakeSystem()
        fake.status_on_read = "idle"
        with self.assertRaisesRegex(ValueError, "start 失败"):
            fake.system.start(COMMAND)
        self.assertEqual(fake.keys, [])

    def test_rejection_that_never_becomes_ready_fails_safely(self):
        for status, ready in (("blocked", True), ("idle", False)):
            with self.subTest(status=status, ready=ready):
                fake = FakeSystem(on_enter=status, ready_after=ready)
                with self.assertRaisesRegex(ValueError, "start 失败"):
                    fake.system.start(COMMAND)
                self.assertEqual((fake.keys, fake.starts),
                                 (["down", "down", "Enter"], 1))
                self.assertGreaterEqual(fake.now, 30)

    def test_dialog_is_ignored_unless_agent_is_blocked_or_unknown(self):
        fake = FakeSystem(status="idle", failure_status="idle")
        with self.assertRaisesRegex(ValueError, "start 失败"):
            fake.system.start(COMMAND)
        self.assertEqual((fake.reads, fake.keys), (0, []))

    def test_normal_start_and_prompt_do_not_read_ui(self):
        fake = FakeSystem(status="idle", fail_start=False)
        fake.system.start(COMMAND)
        fake.system.prompt(fake.name, "hi")
        self.assertEqual((fake.reads, fake.keys, fake.gets), (0, [], 1))

    def test_pane_migration_still_resolves_identity_by_agent_name(self):
        # pane 号换代后仍按 agent 名定位：旧 pane 只是命令行参数，不再要求相等。
        fake = FakeSystem(status="idle", fail_start=False)
        fake.pane = "w9:p8E"
        fake.system.prompt(fake.name, "hi")
        self.assertEqual(fake.prompt_texts, ["hi"])

    def test_missing_identity_field_is_named_in_error(self):
        for field, pattern in (("session", "会话 ID"), ("cwd", "工作目录")):
            with self.subTest(field=field):
                fake = FakeSystem(status="idle", fail_start=False)
                fake.system.call = Mock(side_effect=lambda *args, **kwargs: {
                    "agent": {"name": fake.name, "agent": "claude",
                              "pane_id": fake.pane,
                              "cwd": None if field == "cwd" else "/repo",
                              "agent_session": {"value": None if field == "session" else "sid"},
                              "agent_status": "idle", "interactive_ready": True}})
                with self.assertRaisesRegex(ValueError, pattern):
                    fake.system.prompt(fake.name, "hi")


class CallErrorTests(unittest.TestCase):
    def test_call_keeps_only_error_code_and_generic_message(self):
        self.system = runtime.System(Path("/repo"))
        payload = ('{"id":"cli:agent:prompt","error":{"code":"agent_blocked",'
                   '"message":"secret token abc"}}')
        cases = [("stderr", payload, "agent_blocked"),
                 ("stdout", payload, "agent_blocked"),
                 ("stderr", "secret boom", None)]
        for stream, body, code in cases:
            with self.subTest(stream=stream, code=code):
                result = Mock(returncode=1, stdout="", stderr="")
                setattr(result, stream, body)
                with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                        runtime.subprocess, "run", return_value=result):
                    with self.assertRaises(ValueError) as caught:
                        self.system.call("agent", "prompt", "deploy-desk", "原文")
                self.assertEqual(getattr(caught.exception, "code", None), code)
                self.assertNotIn("secret", str(caught.exception))
                if code:
                    self.assertIsInstance(caught.exception, runtime.HerdrError)
                    # 可诊断的就是这个限长机器码，不含 message 原文。
                    self.assertEqual(str(caught.exception),
                                     f"herdr agent prompt 失败（1） code={code}")


class ReadPaneTests(unittest.TestCase):
    def setUp(self):
        self.system = runtime.System(Path("/repo"))

    def test_read_pane_text_and_short_errors(self):
        done = Mock(returncode=0, stdout="screen text")
        with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                runtime.subprocess, "run", return_value=done) as command:
            self.assertEqual(self.system.read_pane(PANE), "screen text")
            command.assert_called_once_with(
                ["herdr", "pane", "read", PANE, "--source", "visible",
                 "--lines", "120"], capture_output=True, text=True,
                timeout=45, check=False)
        failed = Mock(returncode=2, stdout="secret screen", stderr="secret")
        with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                runtime.subprocess, "run", return_value=failed):
            with self.assertRaises(ValueError) as caught:
                self.system.read_pane(PANE)
            self.assertNotIn("secret", str(caught.exception))
        with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                runtime.subprocess, "run",
                side_effect=subprocess.TimeoutExpired("herdr", 45)):
            with self.assertRaises(TimeoutError):
                self.system.read_pane(PANE)
        with patch.dict(os.environ, {"HERDR_ENV": "0"}), patch.object(
                runtime.subprocess, "run") as command:
            with self.assertRaises(ValueError):
                self.system.read_pane(PANE)
            command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
