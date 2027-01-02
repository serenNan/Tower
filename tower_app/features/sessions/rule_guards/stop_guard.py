#!/usr/bin/env python3
"""stop_guard.py — Stop hook：回复末尾缺 `AWAITING:` 就打回补写（每轮最多一次）；回复超标只留痕不拦。

只在 herdr pane 里的交互会话生效（有 HERDR_PANE_ID 且 transcript 的 entrypoint 是 cli）：`claude -p` 等脚本调用不受影响。
留痕写 $TOWER_REPLY_LINT_LOG（默认主仓库 .local/reply_lint.log，超 1MB 轮转一份），
只记计数与命中的文件名/函数名，不写回复全文。只用标准库；任何异常静默放行。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

AWAIT_RE = re.compile(r"(?m)^[ \t⏺●]*AWAITING:[ \t]*(.*)$")  # 与 board_status.py 同口径
FENCE_RE = re.compile(r"```.*?```", re.S)
BULLET_RE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.、])\s+")
FILENAME_RE = re.compile(r"(?<![/\w.-])[\w-]+\.(?:py|ts|tsx|js|mjs|sh|toml|ya?ml|swift)\b")
LINEREF_RE = re.compile(r"\.\w{1,5}:\d+\b")
FUNC_RE = re.compile(r"\b[a-z_][a-z0-9_]{2,}\(\)")
MAX_CHARS, MAX_BULLETS = 150, 5
REASON = "回复末尾缺 `AWAITING:` 行（看板「在等你」靠它生成）。请只补一段 AWAITING（无待办写 `AWAITING: 无`），不要重复正文。"
TAIL_BYTES = 512 * 1024
LOG_CAP = 1024 * 1024


def log_path():
    default = Path(__file__).resolve().parents[4] / ".local" / "reply_lint.log"
    return Path(os.environ.get("TOWER_REPLY_LINT_LOG") or default)


def _tail_rows(path):
    with open(path, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        fh.seek(max(0, size - TAIL_BYTES))
        lines = fh.read().split(b"\n")
    for raw in reversed(lines):
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def read_turn(event):
    """-> (本轮最后一条助手文本, entrypoint)。文本优先用宿主给的 last_assistant_message；
    entrypoint 取自 transcript（交互会话是 cli，`claude -p` 是 sdk-cli），读不到为空。"""
    given = event.get("last_assistant_message")
    text = given if isinstance(given, str) and given.strip() else None
    entry = ""
    path = event.get("transcript_path")
    if not path:
        return text or "", entry
    for row in _tail_rows(path):
        entry = entry or row.get("entrypoint", "")
        if text is not None and entry:
            break
        if text is not None:
            continue
        if row.get("type") == "user" and not row.get("isMeta") and _is_human(row):
            text = ""
        elif row.get("type") == "assistant":
            content = (row.get("message") or {}).get("content")
            parts = [content] if isinstance(content, str) else [
                b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]
            if any(p.strip() for p in parts):
                text = "\n".join(parts)
    return text or "", entry


def _is_human(row):
    content = (row.get("message") or {}).get("content")
    return isinstance(content, str) or any(
        isinstance(b, dict) and b.get("type") == "text" for b in content or [])


def lint(text):
    """-> 超标项列表（空 = 合规）。只看 AWAITING 之前的正文，代码块不计。"""
    match = AWAIT_RE.search(text)
    body = FENCE_RE.sub("", text[:match.start()] if match else text)
    issues = []
    chars = len(re.sub(r"[\s*`#>|:-]", "", body))
    bullets = len(BULLET_RE.findall(body))
    if chars > MAX_CHARS:
        issues.append(f"chars={chars}")
    if bullets > MAX_BULLETS:
        issues.append(f"bullets={bullets}")
    for name, rx in (("file", FILENAME_RE), ("lineref", LINEREF_RE), ("func", FUNC_RE)):
        hits = sorted(set(rx.findall(body)))[:5]
        if hits:
            issues.append(f"{name}={','.join(hits)}")
    return issues


def write_log(session, issues):
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > LOG_CAP:
        path.replace(path.with_suffix(".log.1"))
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{session}\t{' '.join(issues)}\n")


def decide(event, text):
    """-> 要打回时返回 hook 输出 dict，否则 None。"""
    if event.get("stop_hook_active") or not text.strip() or AWAIT_RE.search(FENCE_RE.sub("", text)):
        return None
    return {"decision": "block", "reason": REASON}


def main():
    try:
        if not os.environ.get("HERDR_PANE_ID"):
            return
        event = json.load(sys.stdin)
        text, entry = read_turn(event)
        if entry != "cli":
            return
        issues = lint(text) if text.strip() else []
        if issues:
            write_log(event.get("session_id", "?"), issues)
        out = decide(event, text)
        if out:
            print(json.dumps(out, ensure_ascii=False))
    except Exception:
        return


if __name__ == "__main__":
    main()
