import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tower_plugins.desktop_monitor.cli import destination, validate, write_status
from tower_plugins.desktop_monitor.core import (
    EventFilter, MessageEvent, Monitor, MonitorConfig, Rule, load_config,
)
from tower_plugins.desktop_monitor.source import MacOSOCR, NotificationAdapter, OCRFallback


class TestMonitorCore(unittest.TestCase):
    def setUp(self):
        self.event = MessageEvent("wechat", "项目群", "小王", "今晚发布", 100.0, "ax")
        self.config = MonitorConfig({}, "-100")

    def test_default_accepts_wechat_and_feishu_but_denies_unsupported_app(self):
        event = MessageEvent("feishu", "项目群", "小王", "今晚发布", 100.0, "ax")
        self.assertTrue(EventFilter(self.config).matches(event))
        event = MessageEvent("mail", "项目群", "小王", "今晚发布", 100.0, "ax")
        self.assertFalse(EventFilter(self.config).matches(event))

    def test_blacklist_rejects_matching_conversation_or_keyword(self):
        self.config = MonitorConfig({"wechat": Rule(("闲聊群",), ("私密",))}, "-100")
        self.assertTrue(EventFilter(self.config).matches(self.event))
        self.assertFalse(EventFilter(self.config).matches(
            MessageEvent("wechat", "闲聊群", "小王", "今晚发布", 100.0, "ax")))
        self.assertFalse(EventFilter(self.config).matches(
            MessageEvent("wechat", "项目群", "小王", "私密事项", 100.0, "ax")))

    def test_fingerprint_deduplicates_without_retaining_preview(self):
        send = Mock()
        monitor = Monitor(self.config, send, dedupe_seconds=60)
        self.assertTrue(monitor.process(self.event))
        self.assertFalse(monitor.process(self.event))
        self.assertEqual(send.call_count, 1)
        state = monitor.health.as_dict()
        self.assertNotIn("今晚发布", json.dumps(state, ensure_ascii=False))
        self.assertEqual(state["forwarded"], 1)
        self.assertEqual(state["duplicates"], 1)

    def test_failure_is_categorized_without_preview(self):
        send = Mock(side_effect=RuntimeError("network unavailable"))
        monitor = Monitor(self.config, send, retries=1)
        self.assertFalse(monitor.process(self.event))
        state = monitor.health.as_dict()
        self.assertEqual(state["last_error"], "transport_failed")
        self.assertNotIn("今晚发布", json.dumps(state, ensure_ascii=False))

    def test_load_config_keeps_default_monitoring(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "monitor.json"
            path.write_text('{"telegram_chat": "-100", "block": {"feishu": {"conversations": ["私密群"]}}}', encoding="utf-8")
            config = load_config(path)
        self.assertEqual(config.telegram_chat, "-100")
        self.assertFalse(config.ocr_enabled)
        self.assertTrue(EventFilter(config).matches(
            MessageEvent("feishu", "任意", "A", "x", 1, "ax")))
        self.assertFalse(EventFilter(config).matches(
            MessageEvent("feishu", "私密群", "A", "x", 1, "ax")))

    def test_validate_requires_telegram_and_status_never_retains_preview(self):
        with self.assertRaisesRegex(ValueError, "telegram_chat"):
            validate(MonitorConfig({}, ""))
        monitor = Monitor(self.config, Mock())
        monitor.process(self.event)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "status.json"
            write_status(path, monitor)
            status = path.read_text(encoding="utf-8")
        self.assertIn('"forwarded": 1', status)
        self.assertNotIn("今晚发布", status)

    def test_current_destination_uses_tower_channel(self):
        with patch("tower_plugins.telegram.tg_api.tg_chat", return_value="-100"):
            self.assertEqual(destination(MonitorConfig({}, "current")), "-100")

    def test_load_config_keeps_configured_topic(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "monitor.json"
            path.write_text('{"telegram_chat": "tower-board", "telegram_thread": 4}', encoding="utf-8")
            config = load_config(path)
        self.assertEqual(config.telegram_thread, 4)


class TestPassiveSources(unittest.TestCase):
    def test_adapter_only_normalizes_supported_visible_payloads(self):
        adapter = NotificationAdapter()
        event = adapter.ingest({"app": "WeChat", "title": "项目群", "subtitle": "小王", "body": "今晚发布"}, 1)
        self.assertEqual(event, MessageEvent("wechat", "项目群", "小王", "今晚发布", 1, "accessibility"))
        self.assertIsNone(adapter.ingest({"app": "Safari", "body": "x"}, 1))
        self.assertIsNone(adapter.ingest({"app": "飞书", "title": "群", "body": ""}, 1))

    def test_ocr_is_disabled_by_default(self):
        fallback = OCRFallback()
        self.assertFalse(fallback.enabled)
        self.assertIsNone(fallback.ingest(b"pixels", 1))

    def test_ocr_parser_uses_only_configured_region(self):
        with patch("subprocess.run") as run:
            run.return_value.stdout = '{"lines": ["WeChat", "项目群", "小王", "今晚发布"]}'
            event = MacOSOCR("/tmp/bridge").read((100, 0, 400, 200), 1, display=1)
        self.assertEqual(event, MessageEvent("wechat", "项目群", "小王", "今晚发布", 1, "ocr"))
        self.assertEqual(run.call_args.args[0][1:5], ["--display", "1", "--ocr", "100"])

    def test_ocr_uses_a_single_visual_app_hint_without_saving_pixels(self):
        with patch("subprocess.run") as run:
            run.return_value.stdout = '{"lines": ["项目群", "今晚发布"], "app_hints": ["wechat"]}'
            event = MacOSOCR("/tmp/bridge").read((100, 0, 400, 200), 1)
        self.assertEqual(event.app, "wechat")

    def test_ocr_rejects_region_without_an_app_label(self):
        with patch("subprocess.run") as run:
            run.return_value.stdout = '{"lines": ["项目群", "小王", "今晚发布"]}'
            self.assertIsNone(MacOSOCR("/tmp/bridge").read((100, 0, 400, 200), 1))


if __name__ == "__main__":
    unittest.main()
