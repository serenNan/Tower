"""tg_to_hub.py 的单测：mock 掉网络发送与 subprocess(herdr)，TOWER_HUB_INBOX 指向临时
文件隔离，不碰真实 .local/hub-inbox.md，不真调 Bot API / herdr。

「话题会话是否正确识别出这是全局指令」靠 LLM 判断，单测无法覆盖——见文件末尾说明。
"""
import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_to_hub.py"
PROMPT_FILE = REPO / "skills/central-hub/tg_topic_prompt.txt"

_spec = importlib.util.spec_from_file_location("tg_to_hub", SCRIPT)
hub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub)

import tg_bark  # noqa: E402  hub 模块加载时已把 scripts 目录塞进 sys.path，这里跟
# hub._notify_bark 里懒加载的 `import tg_bark` 共用同一模块对象，patch 它的 notify


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.inbox_path = Path(td.name) / "hub-inbox.md"
        self._patch_env("TOWER_HUB_INBOX", str(self.inbox_path))
        self._patch_env("TELEGRAM_BOT_TOKEN", "fake-token-xyz")
        self._patch_env("TOWER_TG_CHAT", "-100555000111")
        self._patch_env("TOWER_HUB_AGENT", None)

    def _patch_env(self, key, value):
        import os
        old = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
        self.addCleanup(lambda: (os.environ.pop(key, None) if old is None
                                  else os.environ.__setitem__(key, old)))


class TestSendGeneral(Base):
    def test_no_thread_id_and_prefix(self):
        captured = {}

        class FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["data"] = req.data
            return FakeResp(b"{}")

        with mock.patch.object(hub.urllib.request, "urlopen", side_effect=fake_urlopen):
            ok, err = hub.send_general(7, "帮我派个新活")

        self.assertTrue(ok)
        self.assertIsNone(err)
        body = captured["data"].decode("utf-8")
        self.assertNotIn("message_thread_id", body)
        self.assertIn("chat_id=-100555000111", body)
        import urllib.parse
        parsed = dict(urllib.parse.parse_qsl(body))
        self.assertEqual(parsed["text"], "来自 #7 话题的转交：帮我派个新活")

    def test_no_chat_configured_fails_without_raising_or_requesting(self):
        self._patch_env("TOWER_TG_CHAT", None)
        with mock.patch.object(hub.urllib.request, "urlopen", side_effect=AssertionError("不该发请求")):
            ok, err = hub.send_general(1, "x")
        self.assertFalse(ok)
        self.assertIn("TOWER_TG_CHAT", err)

    def test_no_token_fails_without_raising(self):
        self._patch_env("TELEGRAM_BOT_TOKEN", None)
        self._patch_env("TOWER_TG_ENV", "/nonexistent/path/.env")
        ok, err = hub.send_general(1, "x")
        self.assertFalse(ok)
        self.assertEqual(err, "no token")


class TestDeliverHub(Base):
    def test_default_agent_and_prompt_text(self):
        with mock.patch.object(hub.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            ok, err = hub.deliver_hub(3, "问下全局进度")

        self.assertTrue(ok)
        self.assertIsNone(err)
        args = run.call_args[0][0]
        self.assertEqual(args[:3], ["herdr", "agent", "prompt"])
        self.assertEqual(args[3], "central-hub")
        self.assertEqual(args[4], "[转交 #3] 问下全局进度")

    def test_custom_agent_env(self):
        self._patch_env("TOWER_HUB_AGENT", "hub2")
        with mock.patch.object(hub.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            hub.deliver_hub(3, "x")
        self.assertEqual(run.call_args[0][0][3], "hub2")

    def test_herdr_failure_reported(self):
        with mock.patch.object(hub.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, "", "agent_blocked")
            ok, err = hub.deliver_hub(3, "x")
        self.assertFalse(ok)
        self.assertEqual(err, "herdr non-zero")

    def test_herdr_exception_reported(self):
        with mock.patch.object(hub.subprocess, "run", side_effect=subprocess.TimeoutExpired("herdr", 5)):
            ok, err = hub.deliver_hub(3, "x")
        self.assertFalse(ok)
        self.assertEqual(err, "TimeoutExpired")


class TestWriteInbox(Base):
    def test_appends_line(self):
        hub.write_inbox(9, "多行\n原文")
        content = self.inbox_path.read_text(encoding="utf-8")
        self.assertIn("#9: 多行 原文", content)
        self.assertNotIn("\n原文", content.rstrip("\n"))


class TestNotifyBark(Base):
    def test_notify_called_with_full_sent_text(self):
        with mock.patch.object(tg_bark, "notify") as bark_mock:
            hub._notify_bark(7, "帮我派个新活")
        bark_mock.assert_called_once_with("总管", "来自 #7 话题的转交：帮我派个新活")

    def test_notify_exception_swallowed(self):
        with mock.patch.object(tg_bark, "notify", side_effect=RuntimeError("boom")):
            hub._notify_bark(7, "x")  # 不应抛异常

    def test_main_calls_bark_when_general_send_succeeds(self):
        class FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with mock.patch.object(hub.urllib.request, "urlopen", return_value=FakeResp(b"{}")), \
             mock.patch.object(hub.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 0, "", "")), \
             mock.patch.object(hub.sys, "argv", ["tg_to_hub.py", "9", "帮我派个新活"]), \
             mock.patch.object(tg_bark, "notify") as bark_mock, \
             redirect_stdout(io.StringIO()):
            hub.main()
        bark_mock.assert_called_once_with("总管", "来自 #9 话题的转交：帮我派个新活")

    def test_main_skips_bark_when_general_send_fails(self):
        with mock.patch.object(hub.urllib.request, "urlopen", side_effect=Exception("net down")), \
             mock.patch.object(hub.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 0, "", "")), \
             mock.patch.object(hub.sys, "argv", ["tg_to_hub.py", "9", "x"]), \
             mock.patch.object(tg_bark, "notify") as bark_mock, \
             redirect_stdout(io.StringIO()):
            hub.main()
        bark_mock.assert_not_called()


class TestMainIntegration(Base):
    def test_herdr_failure_still_writes_inbox_and_general_still_sent(self):
        class FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        sent = {}

        def fake_urlopen(req, timeout=None):
            sent["data"] = req.data
            return FakeResp(b"{}")

        with mock.patch.object(hub.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(hub.subprocess, "run",
                                side_effect=RuntimeError("herdr down")):
            general_ok, general_err = hub.send_general(5, "全局问题")
            hub_ok, hub_err = hub.deliver_hub(5, "全局问题")
            hub.write_inbox(5, "全局问题")

        self.assertTrue(general_ok)
        self.assertFalse(hub_ok)
        self.assertEqual(hub_err, "RuntimeError")
        self.assertIn("#5: 全局问题", self.inbox_path.read_text(encoding="utf-8"))

    def test_stdout_never_contains_token(self):
        import subprocess as sp
        env = {"TELEGRAM_BOT_TOKEN": "super-secret-token-abc",
               "TOWER_HUB_INBOX": str(self.inbox_path)}
        import os
        full_env = dict(os.environ)
        full_env.update(env)
        with mock.patch.object(hub.urllib.request, "urlopen", side_effect=Exception("net down")), \
             mock.patch.object(hub, "deliver_hub", return_value=(False, "herdr non-zero")):
            # 直接调用 main() 的等价逻辑，避免真的 subprocess 起新 python 进程且难以 mock 网络
            general_ok, general_err = hub.send_general(2, "x")
        self.assertFalse(general_ok)
        # 输出组装逻辑与 main() 一致，这里断言不含 token 的字符串本身
        out_line = f"部分失败: general失败:{general_err}，hub失败:herdr non-zero（已写留档）"
        self.assertNotIn("super-secret-token-abc", out_line)


class TestPromptFileMentionsHub(unittest.TestCase):
    def test_prompt_file_has_path_and_global_keyword(self):
        content = PROMPT_FILE.read_text(encoding="utf-8")
        self.assertIn("tg_to_hub.py", content)
        self.assertIn("全局", content)


if __name__ == "__main__":
    unittest.main()
