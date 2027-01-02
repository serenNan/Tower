#!/usr/bin/env python3
"""tg_turn.py — 「本轮范围」transcript 解析，从 tg_topic_push.py 抽出来给它和
tg_reply_guard.py 共用（两边都要知道"这轮是不是 TG 入站"，别各写一份）。

「本轮范围」定义：先找 transcript 里最后一条真实用户消息 U（非纯 tool_result），
再从 U 往前找最近一条带文本的 assistant 回复 B（跳过 tool_use-only 的 assistant
消息、sidechain、纯 tool_result 的 user 消息）——B 是"上一轮"的收尾，不含在本轮内。
工具执行中途排队到达的消息（attachment/queued_command）跟真实用户消息同等看待。
本轮范围就是 (B, U] 这段区间里的所有真实用户文本消息，按原顺序返回；找不到 B 时
区间从 transcript 开头算起。这样话题消息和紧跟着排队的其它用户文本（如
SendMessage）会被一起收进同一轮，不止看最后一条。

`current_turn_is_tg`：本轮范围内只要出现过 TG 来源标记（话题路由的裸 `[TG #`
前缀，或 Telegram 插件注入的 `<channel source="...">` 标签且 source 里含
"telegram"——真实值是 "plugin:telegram:telegram" 这种带命名空间的写法，2026-09-15
从总管会话 transcript 实测核实过，不是简单等于 "telegram"）就算 TG 入站；
transcript 缺失/解析失败/为空一律返回 False——这是有意的 fail-closed：判不出
渠道就当作"不是 TG"，调用方（渠道硬拦）据此拒绝往 TG 发，宁可多拦一条也别把
终端内容误发去 TG（跟本文件其它异常处理的 fail-open 哲学不同，是业务判断，
不是 bug 兜底）。

不 import 台账模块（台账只读文件或走 subprocess），hook 入口按路径调用也能用。
"""
import json
import re
from tower_app.features.web.core import fail_log

TG_TOPIC_PREFIX = "[TG #"
# 2026-09-15 实测修正：话题群 General（不进子话题，没有 [TG #N] 前缀）里发消息，插件
# 注入的 channel 标签 source 真实值是 "plugin:telegram:telegram"（从总管会话
# transcript 里 grep 核实过），不是猜测的裸 "telegram"——按"source 里含 telegram"
# 判断，而不是拿一段固定前缀字符串死等，兼容这种带命名空间的写法。
_CHANNEL_SOURCE_RE = re.compile(r'<channel source="([^"]*)"')


def _has_tg_channel_tag(text):
    m = _CHANNEL_SOURCE_RE.search(text)
    return bool(m and "telegram" in m.group(1))


def _read_records(transcript_path):
    """整个 transcript 解析成记录列表(顺序)；文件不存在/读失败返回空列表。"""
    if not transcript_path:
        return []
    try:
        with open(transcript_path, encoding="utf-8") as f:
            lines = f.readlines()
    except Exception:
        fail_log.note()
        return []
    records = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def _user_text(record):
    """一条 user 记录里的真实文本；纯 tool_result（无 text 块）返回空串。"""
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        texts = [b.get("text", "") for b in content
                 if isinstance(b, dict) and b.get("type") == "text"]
        return "".join(texts).strip()
    return ""


def _attachment_text(record):
    """工具执行中途到达的消息(TG/终端/SendMessage)记成 attachment/queued_command，
    不是 type=user（2026-10-11 #6 语音前台实测）；返回它的 prompt 文本，别的记录返回空串。"""
    att = record.get("attachment") or {}
    if record.get("type") != "attachment" or att.get("type") != "queued_command":
        return ""
    return _user_text({"message": {"content": att.get("prompt")}})


def _inbound_text(record):
    """一条入站记录(真实用户消息或排队消息)的文本；sidechain/非入站返回空串。"""
    if record.get("isSidechain") or record.get("isCompactSummary"):  # 压缩摘要不是用户说的话
        return ""
    if record.get("type") == "user":
        return _user_text(record)
    return _attachment_text(record)


def _find_last_real_user(records):
    """倒序找最后一条入站消息(真实用户消息或排队消息，非纯 tool_result)，
    返回 (下标, 文本)；找不到返回 (-1, "")。"""
    for i in range(len(records) - 1, -1, -1):
        text = _inbound_text(records[i])
        if text:
            return i, text
    return -1, ""


def _previous_assistant_text_boundary(records, start_idx):
    """从 start_idx 往前找最近一条带文本的 assistant 回复的下标（跳过 tool_use-only
    的 assistant 消息和 sidechain）；找不到返回 -1（区间从头算起）。"""
    for i in range(start_idx, -1, -1):
        d = records[i]
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        content = (d.get("message") or {}).get("content") or []
        if any(isinstance(b, dict) and b.get("type") == "text" and b.get("text") for b in content):
            return i
    return -1


def _current_turn_user_records(records):
    """本轮范围内的真实用户文本消息列表，[(下标, 文本), ...]按原顺序。"""
    u_idx, _ = _find_last_real_user(records)
    if u_idx == -1:
        return []
    boundary = _previous_assistant_text_boundary(records, u_idx - 1)
    out = []
    for i in range(boundary + 1, u_idx + 1):
        text = _inbound_text(records[i])
        if text:
            out.append((i, text))
    return out


def current_turn_is_tg(transcript_path):
    """本轮范围内任一真实用户文本带 TG 来源标记就算 TG 入站，见文件头部注释。"""
    turn = _current_turn_user_records(_read_records(transcript_path))
    return any(t.startswith(TG_TOPIC_PREFIX) or _has_tg_channel_tag(t) for _, t in turn)
