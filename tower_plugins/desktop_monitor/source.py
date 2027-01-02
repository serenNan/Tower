"""通知来源适配层；输入必须来自系统已暴露的文本。"""
import json
import subprocess
from pathlib import Path

from .core import MessageEvent


APPS = {"wechat": "wechat", "weixin": "wechat", "微信": "wechat", "飞书": "feishu", "feishu": "feishu", "lark": "feishu"}


class NotificationAdapter:
    def ingest(self, payload, observed_at):
        app = APPS.get(str(payload.get("app", "")).strip().lower())
        preview = str(payload.get("body", "")).strip()
        conversation = str(payload.get("title", "")).strip()
        if not app or not preview:
            return None
        return MessageEvent(app, conversation, str(payload.get("subtitle", "")).strip(), preview, observed_at, "accessibility")


class OCRFallback:
    def __init__(self, enabled=False):
        self.enabled = enabled

    def ingest(self, pixels, observed_at):
        if not self.enabled:
            return None
        raise RuntimeError("OCR fallback is not implemented; no pixels were retained")


class MacOSOCR:
    """调用项目自带 Swift helper；只处理用户配置的像素区域。"""
    def __init__(self, helper):
        self.helper = Path(helper)
        self.last_text_seen = False
        self.last_app_labeled = False

    def read(self, region, observed_at, display=0):
        if len(region) != 4 or any(value < 0 for value in region) or not region[2] or not region[3]:
            raise ValueError("OCR region must be x, y, width, height")
        self.last_text_seen = self.last_app_labeled = False
        proc = subprocess.run(
            [str(self.helper), "--display", str(display), "--ocr", *(str(value) for value in region)],
            capture_output=True, text=True, check=True, timeout=10,
        )
        payload = json.loads(proc.stdout)
        lines = [line.strip() for line in payload.get("lines", ()) if line.strip()]
        self.last_text_seen = bool(lines)
        if not lines:
            return None
        app_line = next((i for i, line in enumerate(lines) if line.lower() in APPS), None)
        hints = [hint for hint in payload.get("app_hints", ()) if hint in {"wechat", "feishu"}]
        if app_line is None and len(hints) != 1:
            return None
        app = APPS[lines[app_line].lower()] if app_line is not None else hints[0]
        self.last_app_labeled = True
        if app_line is not None:
            lines.pop(app_line)
        if not lines:
            return None
        conversation, *rest = lines
        sender = rest[0] if len(rest) > 1 else ""
        preview = " ".join(rest[1:] if len(rest) > 1 else rest)
        return MessageEvent(app, conversation, sender, preview, observed_at, "ocr") if preview else None
