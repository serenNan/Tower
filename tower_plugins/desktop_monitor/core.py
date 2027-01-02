"""只处理已暴露的通知文本；不接触任何聊天客户端。"""
import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from tower_app.features.web.core import fail_log


@dataclass(frozen=True)
class MessageEvent:
    app: str
    conversation: str
    sender: str
    preview: str
    observed_at: float
    source: str


@dataclass(frozen=True)
class Rule:
    conversations: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class MonitorConfig:
    block: dict[str, Rule]
    telegram_chat: str
    telegram_thread: int | None = None
    ocr_regions: dict[str, tuple[int, int, int, int]] = field(default_factory=dict)
    ocr_enabled: bool = False


def load_config(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    block = {
        app: Rule(tuple(value.get("conversations", ())), tuple(value.get("keywords", ())))
        for app, value in raw.get("block", {}).items()
    }
    regions = {app: tuple(value) for app, value in raw.get("ocr_regions", {}).items()}
    thread = raw.get("telegram_thread")
    return MonitorConfig(
        block, str(raw.get("telegram_chat", "")),
        int(thread) if thread is not None else None,
        regions, bool(raw.get("ocr_enabled", False)),
    )


class EventFilter:
    def __init__(self, config):
        self.config = config

    def matches(self, event):
        if event.app not in {"wechat", "feishu"}:
            return False
        rule = self.config.block.get(event.app, Rule())
        if event.conversation in rule.conversations:
            return False
        text = "\n".join((event.conversation, event.sender, event.preview))
        return not any(word in text for word in rule.keywords)


@dataclass
class Health:
    source: str = "unavailable"
    forwarded: int = 0
    rejected: int = 0
    duplicates: int = 0
    failed: int = 0
    scans: int = 0
    text_seen: int = 0
    app_labeled: int = 0
    last_success: float | None = None
    last_error: str = ""

    def as_dict(self):
        return self.__dict__.copy()


class Monitor:
    def __init__(self, config, send, dedupe_seconds=60, retries=0):
        self.config, self.send = config, send
        self.filter = EventFilter(config)
        self.dedupe_seconds, self.retries = dedupe_seconds, retries
        self.fingerprints = {}
        self.health = Health()

    def _fingerprint(self, event):
        bucket = int(event.observed_at // self.dedupe_seconds)
        raw = "\x1f".join((event.app, event.conversation, event.sender, event.preview, str(bucket)))
        return hashlib.sha256(raw.encode()).hexdigest()

    def process(self, event):
        self.health.source = event.source
        if not self.filter.matches(event):
            self.health.rejected += 1
            return False
        key = self._fingerprint(event)
        if key in self.fingerprints:
            self.health.duplicates += 1
            return False
        self.fingerprints[key] = event.observed_at
        self._prune(event.observed_at)
        for _ in range(self.retries + 1):
            try:
                self.send(event)
                self.health.forwarded += 1
                self.health.last_success = event.observed_at
                self.health.last_error = ""
                return True
            except Exception:
                fail_log.note()
                continue
        self.health.failed += 1
        self.health.last_error = "transport_failed"
        return False

    def _prune(self, now):
        cutoff = now - self.dedupe_seconds * 2
        self.fingerprints = {key: seen for key, seen in self.fingerprints.items() if seen >= cutoff}
