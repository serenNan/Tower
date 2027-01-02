"""会话最后真实活动：只认用户/助手/工具条目，系统摘要与伪用户摘要不算。

为什么不能用 transcript 的 mtime：会话早已空闲，Claude 仍会往文件里追加压缩摘要
（system/compact_boundary、isCompactSummary 伪用户消息、isMeta 注入），mtime 一直是新的，
「最近五分钟有写入」于是永久成立，常驻台天天被跳过。判据改成条目里的活动时间。

两条安全底线，缺一就报「读不清」让调用方跳过，绝不假设空闲：
- 最新一条真实活动必须带可解析时间；推不出时间就整条算读不清，不拿更早的活动冒充；
- 尾部窗口可能整块被摘要占满，要按块往前回溯到真实活动；回溯完还没读到就是读不清。
"""
import json
import os
import re

# 每次读取的块大小：从文件尾往前按块回溯，避免把整份 transcript 读进内存。
TAIL_BYTES = 2 * 1024 * 1024
# 回溯上限：再往前就没必要（比任何一次交接等待都长得多），超过即算读不清。
MAX_BYTES = 64 * 1024 * 1024
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
# 这些是机器注入的壳，不是人说的话。
DROP_PREFIXES = ("<environment_context", "<cross-session-message", "<task-notification",
                 "<command-name>", "<local-command-", "[Request interrupted")
SYSTEM_PREFIXES = ("<system-reminder>",)


def to_epoch(text):
    """条目里的 ISO 时间 -> epoch 秒；读不懂或没有时区返回 None。"""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        from datetime import datetime
        got = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if got.tzinfo is None:
        return None
    return got.timestamp()


def _texts(content):
    if isinstance(content, str):
        return [content]
    out = []
    for block in content or []:
        if isinstance(block, dict) and isinstance(block.get("text"), str):
            out.append(block["text"])
    return out


def _human(text):
    """去掉注入壳之后还剩人话吗（全被过滤掉就说明这条不是人的活动）。"""
    if not isinstance(text, str):
        return False
    text = REMINDER.sub("", text).strip()
    if not text or text.startswith(SYSTEM_PREFIXES + DROP_PREFIXES):
        return False
    return True


def counts(entry, side=False):
    """这条是否算活动：用户/助手/工具/附件都算；摘要、系统事件、旁链、注入壳都不算。"""
    if not isinstance(entry, dict):
        return False
    if entry.get("isSidechain") and not side:
        return False
    if entry.get("isCompactSummary") or entry.get("isMeta"):
        return False
    if entry.get("type") not in ("user", "assistant"):
        return False
    message = entry.get("message") or {}
    if not isinstance(message, dict):
        return False
    content = message.get("content")
    blocks = content if isinstance(content, list) else [content]
    for block in blocks:
        # 附件（图片/文件）也是用户真动过手：有块就算活动，不必有可读文本。
        if isinstance(block, dict) and block.get("type") in ("tool_result", "tool_use",
                                                             "image", "document"):
            return True
    return any(_human(text) for text in _texts(content))


def _raw_line(raw):
    """一行 -> (是否解析成功, 解析结果)；尾部半行与坏行都算解析失败。"""
    try:
        return True, json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return False, None


def _chunks(path, limit=MAX_BYTES):
    """从文件尾往前逐块产出 (字节串, 是否已到文件头, 块首是否截断了行)。"""
    with open(os.fspath(path), "rb") as handle:
        end = handle.seek(0, 2)
        if end == 0:
            return
        read = 0
        while read < min(end, limit):
            size = min(TAIL_BYTES, end - read)
            start = end - read - size
            handle.seek(start)
            raw = handle.read(size)
            at_head = start == 0
            # 块首之前那个字节不是换行，说明这一行被切开了，首行只是后半段。
            leads_partial = False
            if not at_head:
                handle.seek(start - 1)
                leads_partial = handle.read(1) != b"\n"
            yield raw, at_head, leads_partial
            read += size
            if at_head:
                return


def last_activity(path, limit=MAX_BYTES):
    """-> 最后一条真实活动的 epoch 秒；读不清或最新活动没时间返回 None。

    读不清的三种情况一律返回 None，让调用方跳过这台（不把「读不清」当「很闲」）：
    文件不存在/不是普通文件、尾部连一行可解析的条目都没有、最新一条真实活动没有可用时间戳。
    """
    try:
        target = os.fspath(path)
        if not os.path.isfile(target):
            return None
        chunks = list(_chunks(target, limit))
    except (OSError, TypeError, ValueError):
        return None
    tail = b""  # 已看到的后半段：被块边界切开的那一行的右半边
    for raw, at_head, leads_partial in chunks:
        lines = raw.split(b"\n")
        head = lines.pop(0) if leads_partial else b""
        if tail:
            if lines:
                lines[-1] = lines[-1] + tail  # 接上右半边，恢复成完整一行
            else:
                head, tail = head + tail, b""
            tail = b""
        for line in reversed(lines):
            if not line.strip():
                continue
            parsed, entry = _raw_line(line)
            if not parsed:
                return None  # 尾部有坏行：说不清最后一句是什么，不猜
            if counts(entry):
                return to_epoch(entry.get("timestamp"))
        if at_head:
            break
        tail = head
    return None
