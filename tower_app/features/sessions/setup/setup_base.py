"""宿主探测与共用小件：判断装没装、认领判据、hook 命令串。"""
import json
from pathlib import Path

from . import setup_files as files

HOSTS = ("claude", "codex", "pi", "opencode", "agy")
HOST_TITLES = {"claude": "Claude Code", "codex": "Codex", "pi": "pi", "opencode": "OpenCode",
               "agy": "Antigravity CLI"}
HOST_BINS = {"claude": "claude", "codex": "codex", "pi": "pi", "opencode": "opencode", "agy": "agy"}
HOST_HOMES = {"claude": "~/.claude", "codex": "~/.codex", "pi": "~/.pi", "opencode": "~/.config/opencode",
              "agy": "~/.gemini/antigravity-cli"}


def bin_of(host):
    return files.cli_bin(HOST_BINS[host], f"TOWER_SETUP_{host.upper()}_BIN")


def detect(host):
    """宿主装没装：CLI 在不在，或者它的配置目录在不在（只装了 GUI 也算）。"""
    bin_path = bin_of(host)
    if bin_path and Path(bin_path).exists():
        return True
    return files.expand(HOST_HOMES[host]).is_dir()


def installed_hosts(hosts=None):
    wanted = hosts or HOSTS
    return [h for h in HOSTS if h in wanted and detect(h)]


def matches(entry, item):
    """认领判据：条目里出现这一项的 marker 或 alt_markers 才算自己写的。"""
    markers = [m for m in [item.get("marker"), *(item.get("alt_markers") or ())] if m]
    if not markers:
        return True
    raw = json.dumps(entry, ensure_ascii=False)
    return any(m in raw for m in markers)


def command_of(item, entry_cfg, values):
    """hook 命令：带存在性守卫，脚本没了就静默放行（吞掉宿主喂的 stdin）。"""
    script = values["script"]
    args = " ".join(entry_cfg.get("args", []))
    py = values["python"]
    return f"if [ -f '{script}' ]; then '{py}' '{script}' {args}; else cat >/dev/null 2>&1 || :; fi"


def snake(name):
    """PostToolUse -> post_tool_use（Codex 存信任键用的是蛇形事件名）。"""
    out = []
    for i, ch in enumerate(name):
        if ch.isupper() and i:
            out.append("_")
        out.append(ch.lower())
    return "".join(out)
