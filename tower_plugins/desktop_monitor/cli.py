"""最小 Mac 采集 CLI；仅轮询用户配置的 OCR 区域。"""
import argparse
import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path

from tower_app.features.web.core import fail_log, mirror_plugins, safe_save
from .core import Monitor, load_config
from .source import MacOSOCR
from .telegram import sender


def build_helper(output):
    source = Path(__file__).with_name("macos_probe.swift")
    subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(output)], check=True)


def validate(config):
    errors = []
    if not destination(config):
        errors.append("telegram_chat is required")
    if config.ocr_enabled and not config.ocr_regions:
        errors.append("ocr region is required when OCR is enabled")
    for app, region in config.ocr_regions.items():
        if not app.startswith("notifications-") or not app.removeprefix("notifications-").isdigit():
            errors.append(f"unsupported ocr region: {app}")
        if len(region) != 4 or any(value < 0 for value in region) or not region[2] or not region[3]:
            errors.append(f"invalid ocr region: {app}")
    if errors:
        raise ValueError("; ".join(errors))


def destination(config):
    if config.telegram_chat == "current":
        return mirror_plugins.ask("telegram.chat", default="", safe=True) or ""
    if config.telegram_chat == "tower-board":
        board = Path(__file__).parents[2] / ".local" / "tg-board.json"
        try:
            return str(json.loads(board.read_text(encoding="utf-8"))["chat_id"])
        except (OSError, KeyError, ValueError, TypeError):
            return ""
    return config.telegram_chat


def write_status(path, monitor):
    if not path:
        return
    safe_save.write(path, json.dumps(monitor.health.as_dict(), ensure_ascii=False, sort_keys=True))


def run(config_path, helper, interval, status_path=None):
    config = load_config(config_path)
    validate(config)
    if not config.ocr_enabled:
        raise ValueError("OCR is disabled; set ocr_enabled to true after granting Screen Recording")
    chat_id = destination(config)
    monitor = Monitor(
        replace(config, telegram_chat=chat_id),
        sender(chat_id, config.telegram_thread), retries=1,
    )
    source = MacOSOCR(helper)
    monitor.health.source = "ocr_ready"
    while True:
        now = time.time()
        for name, region in config.ocr_regions.items():
            display = int(name.removeprefix("notifications-"))
            try:
                event = source.read(region, now, display)
            except Exception:
                fail_log.note()
                monitor.health.source = "degraded"
                monitor.health.last_error = "capture_unavailable"
                continue
            monitor.health.scans += 1
            monitor.health.text_seen += int(source.last_text_seen)
            monitor.health.app_labeled += int(source.last_app_labeled)
            if event:
                monitor.process(event)
        write_status(status_path, monitor)
        time.sleep(interval)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tower macOS desktop monitor")
    parser.add_argument("--config", required=True)
    parser.add_argument("--helper")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--status-file")
    parser.add_argument("command", choices=("build-helper", "validate-config", "probe", "run", "status"))
    args = parser.parse_args(argv)
    if args.command == "build-helper":
        if not args.helper:
            parser.error("--helper is required for build-helper")
        build_helper(args.helper)
    elif args.command == "validate-config":
        validate(load_config(args.config))
        print("valid")
    elif args.command == "probe":
        if not args.helper:
            parser.error("--helper is required for probe")
        subprocess.run([args.helper, "--inspect"], check=True)
    elif args.command == "status":
        if not args.status_file:
            parser.error("--status-file is required for status")
        print(Path(args.status_file).read_text(encoding="utf-8"))
    else:
        if not args.helper:
            parser.error("--helper is required for run")
        run(args.config, args.helper, max(args.interval, 0.5), args.status_file)


if __name__ == "__main__":
    main()
