#!/usr/bin/env python3
"""tg_topic_codex.py — tg_topic_push.py 的 Codex Stop hook 分支用到的纯逻辑：解析
Codex rollout jsonl(与 Claude transcript 格式不同,见 tower_plugins.ai_codex 的记录解析)、
算「本轮范围」、推送去重。只被 tg_topic_push.py 单向 import(跟它 import
tg_topic_common 一样的方向),自己不 import tg_topic_push,避免循环。

Codex 与 Claude 的关键差异（详见任务书 codex-sonnet-brief.md）：
- Codex 忙时收到的话题消息 steer 进*当前轮*，不像 Claude 排到下一轮。「本轮范围」按
  hook stdin 给的 turn_id 定位该轮的 `task_started` 事件，从那之后到文件尾都算本轮；
  找不到该 turn_id 就退用最后一个 task_started 之后（`_turn_start_index`）。
- 正文优先取 hook stdin 的 last_assistant_message，为空退到本轮范围内最后一条
  assistant output_text（`resolve_body`）。
- role=user 的 response_item 里,Codex 自动注入的环境块文本以 `<` 开头(如
  `<environment_context>`),不算真实用户文本(`_user_input_text`)。
- 去重按 (session_id, turn_id):Codex 同一轮可能因 steer 多次触发 Stop,只推一次
  (`already_seen`/`mark_seen`,状态文件默认 `.local/tg-topic-push-seen.json`,
  `TOWER_TG_PUSH_SEEN` 可覆盖、调用时读)。

台账走 subprocess，不 import 台账模块(同 tg_topic_push.py)。
"""
import json, os, sys, time
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import fail_log, safe_save
from tower_plugins.telegram.tg_topic_common import inbox_consume  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DEFAULT_SEEN = REPO / ".local" / "tg-topic-push-seen.json"
SEEN_LIMIT = 200
INBOX_TS_TOLERANCE = 5  # 秒,同 tg_topic_push._reply_target 的 Claude 分支


def _seen_path():
    return Path(os.environ.get("TOWER_TG_PUSH_SEEN") or DEFAULT_SEEN)


def _load_seen():
    try:
        with open(_seen_path(), encoding="utf-8") as f:
            return list((json.load(f) or {}).get("keys") or [])
    except FileNotFoundError:  # 第一次还没有
        return []
    except Exception:
        fail_log.note()
        return []


def _save_seen(keys):
    path = _seen_path()
    try:
        safe_save.write(path, json.dumps({"keys": keys[-SEEN_LIMIT:]}))
    except Exception:
        fail_log.note()


def already_seen(session_id, turn_id):
    """turn_id 为空不去重(总是放行,不误伤没有 turn_id 的调用)。"""
    if not turn_id:
        return False
    return f"{session_id or ''}:{turn_id}" in _load_seen()


def mark_seen(session_id, turn_id):
    if not turn_id:
        return
    key = f"{session_id or ''}:{turn_id}"
    keys = _load_seen()
    if key not in keys:
        keys.append(key)
        _save_seen(keys)


def _read_records(path):
    """整个 rollout 按行解析成记录列表(顺序);文件不存在/读失败返回空列表。"""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as f:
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


def _is_task_started(rec, turn_id=None):
    if rec.get("type") != "event_msg":
        return False
    payload = rec.get("payload") or {}
    if payload.get("type") != "task_started":
        return False
    return turn_id is None or payload.get("turn_id") == turn_id


def _turn_start_index(records, turn_id):
    """本轮起点下标(不含 task_started 本身):优先匹配 turn_id 的 task_started;找不到
    退最后一个 task_started;再没有就从头算起(返回 0)。"""
    if turn_id:
        for i in range(len(records) - 1, -1, -1):
            if _is_task_started(records[i], turn_id):
                return i + 1
    for i in range(len(records) - 1, -1, -1):
        if _is_task_started(records[i]):
            return i + 1
    return 0


def _user_input_text(rec):
    """response_item 里 role=user 的真实文本;Codex 自动注入的环境块(以 `<` 开头)
    不算真实用户文本,返回空串。"""
    if rec.get("type") != "response_item":
        return ""
    payload = rec.get("payload") or {}
    if payload.get("type") != "message" or payload.get("role") != "user":
        return ""
    content = payload.get("content") or []
    text = "".join(b.get("text", "") for b in content
                   if isinstance(b, dict) and b.get("type") == "input_text").strip()
    return "" if text.startswith("<") else text


def _assistant_output_text(rec):
    if rec.get("type") != "response_item":
        return ""
    payload = rec.get("payload") or {}
    if payload.get("type") != "message" or payload.get("role") != "assistant":
        return ""
    content = payload.get("content") or []
    return "".join(b.get("text", "") for b in content
                   if isinstance(b, dict) and b.get("type") == "output_text")


def current_turn_user_texts(records, turn_id):
    """本轮范围内(见 _turn_start_index)按原顺序的真实用户文本 [(下标, 文本), ...]。"""
    start = _turn_start_index(records, turn_id)
    return [(i, t) for i in range(start, len(records))
            for t in [_user_input_text(records[i])] if t]


def current_turn_last_assistant_text(records, turn_id):
    """本轮范围内最后一条 assistant output_text;没有返回空串。"""
    start = _turn_start_index(records, turn_id)
    text = ""
    for i in range(start, len(records)):
        t = _assistant_output_text(records[i])
        if t:
            text = t
    return text


def resolve_body(data, records, turn_id):
    """正文:hook stdin 的 last_assistant_message 优先,为空退本轮范围内最后一条
    assistant output_text;都没有返回空串。"""
    text = (data.get("last_assistant_message") or "").strip()
    return text if text else current_turn_last_assistant_text(records, turn_id).strip()


def should_push(records, turn_id, text, push_mode, has_marker):
    """triggered 模式下的推送闸:本轮范围内任一真实用户文本以 `[TG #` 开头,或正文带
    完成/拍板标记;all 模式恒真。"""
    if push_mode != "triggered":
        return True
    turn = current_turn_user_texts(records, turn_id)
    if any(t.startswith("[TG #") for _, t in turn):
        return True
    return has_marker(text)


def _parse_ts(ts_str):
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def codex_reply_target(records, turn_id, pane):
    """本轮最后一条 `[TG #` 用户文本记录的顶层 timestamp + 5 秒为界限,取该 pane 的
    inbox 引用目标并消费掉;非 TG 轮返回 None,不碰 inbox。任何异常吞掉返回 None——
    绝不能因这一步挡发送。"""
    try:
        turn = current_turn_user_texts(records, turn_id)
        tg_texts = [(i, t) for i, t in turn if t.startswith("[TG #")]
        if not tg_texts:
            return None
        last_idx = tg_texts[-1][0]
        ts = _parse_ts(records[last_idx].get("timestamp"))
        max_ts = (ts if ts is not None else time.time()) + INBOX_TS_TOLERANCE
        return inbox_consume(pane, max_ts)
    except Exception:
        fail_log.note()
        return None


def codex_main(push_text, push_mode, has_marker):
    """Codex Stop hook 入口（tg_topic_push._dispatch 见 argv 含 `--runtime codex` 时
    调用，push_text/push_mode/has_marker 由调用方传入，避免反向 import
    tg_topic_push）：stdin 是 hook JSON（session_id/turn_id/transcript_path/cwd/
    last_assistant_message）。不用 CODEX_SESSION_ID 环境变量（可能是外层继承的、不是
    本会话），pane 匹配走 HERDR_PANE_ID，交给 push_text 内部同 Claude 分支处理。"""
    try:
        data = json.load(sys.stdin)
    except Exception:
        return

    session_id = data.get("session_id") or ""
    turn_id = data.get("turn_id") or ""
    if already_seen(session_id, turn_id):
        return

    transcript = data.get("transcript_path")
    records = _read_records(transcript)
    text = resolve_body(data, records, turn_id)
    if not text:
        return
    if not should_push(records, turn_id, text, push_mode, has_marker):
        return

    push_text(os.environ.get("HERDR_PANE_ID"), text, session=session_id,
              transcript=transcript, cwd=data.get("cwd"), turn_id=turn_id)
    mark_seen(session_id, turn_id)
