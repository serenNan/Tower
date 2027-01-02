"""mirror_transcript.py — 读会话 transcript：定位 jsonl、读文件末尾、把一行 JSON 拆成对话条目（claude 与 codex 两种格式）。
路径常量调用时读环境变量。"""
import base64, binascii, re

from tower_app.features.web.core import mirror_peer_envelope as say
from tower_app.features.web.core import message_rows, mirror_locate

REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
DROP = ("<task-notification>", "<command-name>", "<local-command-", "[Request interrupted", "# AGENTS.md instructions", "<environment_context>")
PEER = re.compile(r"<cross-session-message\b([^>]*)>(.*?)(?:</cross-session-message>|$)", re.S)
FROM = re.compile(r'from-name="([^"]*)"')
CHAN = re.compile(r"<channel\b[^>]*>(.*?)(?:</channel>|$)", re.S)  # Telegram 等渠道发来的用户消息
BGSUM = re.compile(r'Background command "(.*?)" (?:completed|failed|was stopped|stopped)(?: \(exit code (\d+)\)| with exit code (\d+))?', re.S)
STATUS = re.compile(r"<status>(.*?)</status>")
TOOL_ID = re.compile(r"<tool-use-id>(.*?)</tool-use-id>")
ANSWERED = re.compile(r'"((?:[^"\\]|\\.)*)"="((?:[^"\\]|\\.)*)"')


# 定位与 TTL 缓存实现在 mirror_locate（这里只做转发，保持既有调用名不变）
_TP = mirror_locate._TP  # 同一个 dict，测试清缓存照旧清这里
_ttl = mirror_locate.ttl
_find = mirror_locate.find
transcript_path = mirror_locate.transcript_path


def chain(path, root=None):
    """路径 -> 段落链；非 Codex rollout（claude/pi/opencode/canonical）返回 None，仍走旧单路径读。"""
    return mirror_locate.chain(path, root)


def _tail_lines(path, tail=2 * 1024 * 1024):
    """-> (末尾 tail 字节切成的行, 是否已读到最前一段开头)。path 可以是路径或段落链（链尾为最新段）。"""
    if not isinstance(path, (str, bytes)) and hasattr(path, "error") and hasattr(path, "path"):
        import tower_app.features.web.core.mirror_chain_read as read
        return read.tail(path, tail) if path else ([], False)
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - tail))
        data = f.read()
    lines = data.split(b"\n")
    return (lines[1:], False) if size > tail else (lines, True)  # 尾部截断时首行可能是半行


def _entry(o, side=False):  # side=True：读 subagent 记录（条目都带 isSidechain）
    """一行 JSON -> (role, content, ts) 或 None（claude 与 codex 两种格式）。"""
    if o.get("isSidechain") and not side:
        return None
    if o.get("type") == "response_item" and isinstance(o.get("payload"), dict):  # codex
        pl = o["payload"]
        blocks = pl.get("content")
        if (pl.get("role") == "user" and isinstance(blocks, list) and len(blocks) == 1
                and isinstance(blocks[0], dict) and blocks[0].get("type") == "input_text"
                and re.fullmatch(r"\s*<turn_aborted>\s*The user interrupted the previous turn on purpose\."
                                 r"[^<]*</turn_aborted>\s*", str(blocks[0].get("text")))):
            return None
        return (pl.get("role"), pl.get("content"), o.get("timestamp")) if pl.get("type") == "message" else None
    if o.get("type") == "message" and isinstance(o.get("message"), dict):
        return message_rows.entry(o["message"], o.get("timestamp"))
    a = o.get("attachment")
    if isinstance(a, dict) and a.get("type") == "queued_command" and isinstance(a.get("prompt"), (str, list)):
        return "user", a["prompt"], o.get("timestamp")  # claude：轮中途插进来的话（用户或其他会话）
    if o.get("isCompactSummary"):
        return None  # 压缩摘要不是用户说的话；对话页只画一行「上下文已压缩」（mirror_transcript_parse）
    if text := _public_notice(o):
        return "assistant", [{"type": "text", "text": text}], o.get("timestamp")
    if o.get("type") in ("user", "assistant") and (side or not o.get("isSidechain")):
        m = o.get("message") or {}
        c = m.get("content")
        if o.get("isMeta") and not (isinstance(c, str) and ("<cross-session-message" in c or c.lstrip().startswith("<channel"))):
            return None  # isMeta 里只留其他会话和 Telegram 等渠道发来的消息
        return m.get("role") or o["type"], c, o.get("timestamp")
    return None


NOTICES = ("A process claiming the address", "Conversation compacted", "Referenced file ", "Read /")  # 系统通知，不算助手说的话


def _public_notice(o):
    """CLI 2.1.310 已核实的公开标题；附件正文和未知机器事件不进入对话。"""
    if o.get("type") == "system":
        if o.get("subtype") == "compact_boundary":
            return None  # 折成一行「上下文已压缩」，由 _parse 单独画
        if (o.get("subtype") == "informational" and o.get("level") in ("notice", "warning", "info", "suggestion")
                and isinstance(o.get("content"), str)):
            return o["content"]
    a = o.get("attachment")
    if o.get("type") != "attachment" or not isinstance(a, dict) or not isinstance(a.get("displayPath"), str):
        return None
    if a.get("type") == "compact_file_reference":
        return "Referenced file " + a["displayPath"]
    if a.get("type") not in ("file", "already_read_file"):
        return None
    content = a.get("content") if isinstance(a.get("content"), dict) else {}
    file = content.get("file") if isinstance(content.get("file"), dict) else {}
    stats = ""
    if content.get("type") == "file_unchanged":
        stats = "unchanged"
    elif content.get("type") == "text" and isinstance(file.get("numLines"), (int, float)):
        stats = f'{file["numLines"]}{"+" if a.get("truncated") else ""} lines'
    elif content.get("type") == "notebook" and isinstance(file.get("cells"), list):
        stats = f'{len(file["cells"])} cells'
    return "Read " + a["displayPath"] + (f" ({stats})" if stats else "")


def _texts(role, content):
    if isinstance(content, str):
        return [content] if role == "user" else []
    ok = ("text", "input_text") if role == "user" else ("text", "output_text")
    return [b.get("text", "") if b.get("type") in ok else b["thinking"]
            for b in content or [] if isinstance(b, dict)
            and (b.get("type") in ok or role == "assistant" and _narration(b))]


def _proto_bytes(data, field):
    """读取有界 protobuf envelope 的 length-delimited 字段；重复字段取最后一个。"""
    def varint(pos):
        value = 0
        for shift in range(0, 70, 7):
            if pos >= len(data) or shift == 63 and data[pos] > 1:
                raise ValueError("invalid varint")
            byte = data[pos]
            pos += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value, pos
        raise ValueError("invalid varint")

    pos, result = 0, None
    while pos < len(data):
        key, pos = varint(pos)
        number, wire = key >> 3, key & 7
        if not 0 < number < 1 << 29:
            raise ValueError("invalid field")
        if wire == 0:
            _, pos = varint(pos)
            continue
        if wire == 2:
            size, pos = varint(pos)
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
        else:
            raise ValueError("unsupported wire type")
        end = pos + size
        if end > len(data):
            raise ValueError("truncated field")
        if number == field and wire == 2:
            result = data[pos:end]
        pos = end
    if result is None:
        raise ValueError("missing field")
    return result


def _narration(block):
    """沿用 Claude 2.1.310 的公开旁白分类：签名 protobuf 2→1→8；未知默认隐藏。"""
    sig, text = block.get("signature"), block.get("thinking")
    if (block.get("type") != "thinking" or not isinstance(text, str) or not text.strip()
            or not isinstance(sig, str) or not 0 < len(sig) <= 16384):
        return False
    try:
        data = base64.b64decode(sig, validate=True)
        for field in (2, 1, 8):
            data = _proto_bytes(data, field)
        return data == b"narration"
    except (ValueError, binascii.Error):
        return False


def answers(content):
    """用户消息里选择题的回答（tool_result）-> ["问题 → 答案", ...]。"""
    out = []
    for b in content if isinstance(content, list) else []:
        if not (isinstance(b, dict) and b.get("type") == "tool_result"):
            continue
        c = b.get("content")
        c = c if isinstance(c, str) else "".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
        if c.startswith("Your questions have been answered") or c.startswith("User has answered"):
            out += [f"{q} → {a}" for q, a in ANSWERED.findall(c)]
    return out


def _background(text):
    """后台命令的完成通知 -> ("bg", 状态, "命令描述 · 退出码 N")；其他任务通知（subagent、Monitor）仍丢掉。"""
    m = BGSUM.search(text)
    if not m:
        return None
    st = STATUS.search(text)
    code = m.group(2) or m.group(3)
    return "bg", st.group(1) if st else "completed", m.group(1) + (f" · 退出码 {code}" if code else "")


def route_messages(path, limit, side, fallback):
    """Codex 分页段走链读（跨段 + 缓存 + 失败退上次快照）；其他 runtime 调 fallback()。"""
    import tower_app.features.web.core.mirror_chain_read as read
    got = read.messages_for(path, limit, side)
    return fallback() if got is None else got


def route_last(path, fallback):
    """同上，取列表摘要用的最后一条真消息；非段落链调 fallback()。"""
    import tower_app.features.web.core.mirror_chain_read as read
    got = read.last_for(path)
    return fallback() if got is None else got


def chain_messages(chain, limit=80, side=False):
    """段落链 -> 最近 limit 条消息（实现在 mirror_chain_read，缓存/快照都在那边）。"""
    import tower_app.features.web.core.mirror_chain_read as read
    return read.messages(chain, limit, side)


def fmt_dur(sec):
    sec = max(0, int(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h} 时 {m} 分" if h else f"{m} 分 {s} 秒" if m else f"{s} 秒"


def _secs(t0, t1):
    from datetime import datetime
    try:
        return (datetime.fromisoformat(t1.replace("Z", "+00:00")) - datetime.fromisoformat(t0.replace("Z", "+00:00"))).total_seconds()
    except (ValueError, AttributeError):
        return None


def _classify(role, text):
    text = REMINDER.sub("", text).strip()
    if not text:
        return None
    if role == "assistant":
        return "ai", "", text
    peer = say.parse_envelope(text)  # 别的 agent 用 msg.py say 直发的信封（格式只认 agent_message_say 那一份；带不带粘贴壳都在里面判）
    text = say.unwrap_paste(text)  # Claude Code 给多行输入套的粘贴壳：用户消息只显示里面的正文
    if peer:
        return "peer", peer["name"], peer["body"].strip(), peer["pane"]  # 第 4 项只有 peer 有：发送方 pane
    m = PEER.search(text)
    if m:
        f = FROM.search(m.group(1))
        return "peer", f.group(1) if f else "其他会话", m.group(2).strip()
    if text.startswith("<channel"):
        m = CHAN.match(text)
        return ("me", "Telegram", m.group(1).strip()) if m and m.group(1).strip() else None
    if text.startswith("<task-notification>"):
        return _background(text)
    return None if text.startswith(DROP) else ("me", "", text)
