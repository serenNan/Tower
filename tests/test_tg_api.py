"""tg_api.py 的单测: token/chat 环境变量隔离,urllib 请求 mock,绝不真调网络。"""
import json
import os
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import urllib.error

from tower_plugins.telegram import tg_api


class EnvIsolatedCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in (tg_api.TOKEN_ENV, tg_api.CHAT_ENV, tg_api.ENV_FILE_VAR)}
        for k in self._saved:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class TestTgChat(EnvIsolatedCase):
    def test_unset_returns_empty_string(self):
        self.assertEqual(tg_api.tg_chat(), "")

    def test_falls_back_to_tower_env_file(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = os.path.join(td, "tower.env")
            with open(cfg, "w", encoding="utf-8") as f:
                f.write("TOWER_TG_CHAT=-100999\n")
            with patch.dict(os.environ, {"TOWER_LOCAL_ENV": cfg}):
                self.assertEqual(tg_api.tg_chat(), "-100999")
                os.environ[tg_api.CHAT_ENV] = ""  # 环境变量设成空串 = 显式停用，不再读文件
                self.assertEqual(tg_api.tg_chat(), "")

    def test_set_returns_value(self):
        os.environ[tg_api.CHAT_ENV] = "-100123"
        self.assertEqual(tg_api.tg_chat(), "-100123")


class TestToken(EnvIsolatedCase):
    def test_env_var_wins(self):
        os.environ[tg_api.TOKEN_ENV] = "envtok"
        self.assertEqual(tg_api._token(), "envtok")

    def test_falls_back_to_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, ".env")
            with open(path, "w", encoding="utf-8") as f:
                f.write('# comment\nTELEGRAM_BOT_TOKEN="filetok"\nOTHER=x\n')
            os.environ[tg_api.ENV_FILE_VAR] = path
            self.assertEqual(tg_api._token(), "filetok")

    def test_missing_everywhere_returns_none(self):
        os.environ[tg_api.ENV_FILE_VAR] = "/nonexistent/path/.env"
        self.assertIsNone(tg_api._token())


class TestTgApiCall(EnvIsolatedCase):
    def setUp(self):
        super().setUp()
        os.environ[tg_api.TOKEN_ENV] = "sekret-token"

    def test_no_token_raises_without_calling_network(self):
        os.environ.pop(tg_api.TOKEN_ENV, None)
        os.environ[tg_api.ENV_FILE_VAR] = "/nonexistent/path/.env"
        with patch("urllib.request.urlopen") as mock_urlopen:
            with self.assertRaises(RuntimeError):
                tg_api.tg_api("createForumTopic", chat_id="-1", name="x")
            mock_urlopen.assert_not_called()

    def test_success_returns_result(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"ok": True, "result": {"message_thread_id": 55}}).encode()
        resp.__enter__.return_value = resp
        with patch("urllib.request.urlopen", return_value=resp):
            result = tg_api.tg_api("createForumTopic", chat_id="-1", name="x")
        self.assertEqual(result, {"message_thread_id": 55})

    def test_api_ok_false_raises_with_description(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"ok": False, "description": "bad request"}).encode()
        resp.__enter__.return_value = resp
        with patch("urllib.request.urlopen", return_value=resp):
            with self.assertRaises(RuntimeError) as cm:
                tg_api.tg_api("createForumTopic", chat_id="-1", name="x")
        self.assertIn("bad request", str(cm.exception))

    def test_network_error_message_has_no_token_or_url(self):
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("timed out")):
            with self.assertRaises(RuntimeError) as cm:
                tg_api.tg_api("createForumTopic", chat_id="-1", name="x")
        msg = str(cm.exception)
        self.assertNotIn("sekret-token", msg)
        self.assertNotIn("api.telegram.org", msg)


class TestRetryableClassification(EnvIsolatedCase):
    """网络性失败(无 HTTP 响应,如 SSL UNEXPECTED_EOF/超时)值得重试;4xx(如
    TOPIC_ID_INVALID)是客户端错误不值得重试;5xx/429 值得重试。"""

    def setUp(self):
        super().setUp()
        os.environ[tg_api.TOKEN_ENV] = "sekret-token"

    def test_ssl_style_url_error_without_response_is_retryable(self):
        with patch("urllib.request.urlopen",
                    side_effect=urllib.error.URLError("[SSL: UNEXPECTED_EOF_WHILE_READING]")):
            with self.assertRaises(tg_api.TgApiError) as cm:
                tg_api.tg_api("deleteForumTopic", chat_id="-1", message_thread_id=55)
        self.assertTrue(cm.exception.retryable)

    def test_http_400_topic_id_invalid_not_retryable(self):
        err = urllib.error.HTTPError("url", 400, "Bad Request: TOPIC_ID_INVALID", {}, None)
        with patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(tg_api.TgApiError) as cm:
                tg_api.tg_api("deleteForumTopic", chat_id="-1", message_thread_id=55)
        self.assertFalse(cm.exception.retryable)

    def test_http_500_retryable(self):
        err = urllib.error.HTTPError("url", 500, "Internal Server Error", {}, None)
        with patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(tg_api.TgApiError) as cm:
                tg_api.tg_api("deleteForumTopic", chat_id="-1", message_thread_id=55)
        self.assertTrue(cm.exception.retryable)

    def test_http_429_retryable(self):
        err = urllib.error.HTTPError("url", 429, "Too Many Requests", {}, None)
        with patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(tg_api.TgApiError) as cm:
                tg_api.tg_api("deleteForumTopic", chat_id="-1", message_thread_id=55)
        self.assertTrue(cm.exception.retryable)

    def test_api_ok_false_not_retryable(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"ok": False, "description": "bad request"}).encode()
        resp.__enter__.return_value = resp
        with patch("urllib.request.urlopen", return_value=resp):
            with self.assertRaises(tg_api.TgApiError) as cm:
                tg_api.tg_api("createForumTopic", chat_id="-1", name="x")
        self.assertFalse(cm.exception.retryable)


if __name__ == "__main__":
    unittest.main()
