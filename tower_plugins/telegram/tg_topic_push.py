#!/usr/bin/env python3
"""tg_topic_push.py — Stop hook：把本轮最后一段 assistant 文本回推到任务话题。

匹配以 pane 为主键：`HERDR_PANE_ID` 命中 state!=closed 任务的 pane 就用它；命中但
台账 session 跟本次 session_id 不同（/compact、重启会换 session_id）则回写台账
（tasks.py 是唯一写入口，这里只 subprocess 调用，失败只记日志不挡发送）。同一 pane
命中多条未关任务视为台账脏，不发、记日志。无 HERDR_PANE_ID 或不中才退用 session_id
匹配 session。无任务或任务无 topic 一律 exit 0 不发。

`TOWER_TG_PUSH_MODE`（调用时读，默认 all）：all 每轮都推（话题=任务详细日志）；triggered
（可选）只在①本轮范围内任一真实用户文本（非纯 tool_result）以 `[TG #` 开头（话题入站
触发——不止看最后一条：话题消息与 SendMessage 同批排队时，最后一条可能是 SendMessage，
只看最后一条会漏推），或②本轮 assistant 文本含独立行 DONE/BLOCKED/PLAN/REPORT 开头、
或含「等拍板」「待拍板」时才推。两种模式都只推「本轮」产生的 assistant 文本——本轮是
纯 tool_use 的空轮（还没出文本就 Stop）一律不推，绝不回溯拼上一轮的旧文本。

「本轮范围」定义（`_current_turn_user_records`，实现在 `tower_app/features/notify/tg/tg_turn.py`——tg_reply_guard.py
判断「本轮是不是 TG 入站」也要用同一套，抽出去共用）：先找 transcript 里最后一条真实
用户消息 U（非纯 tool_result），再从 U 往前找最近一条带文本的 assistant 回复 B（跳过
tool_use-only 的 assistant 消息、sidechain、纯 tool_result 的 user 消息）——B 是「上一轮」
的收尾，不含在本轮内。本轮范围就是 (B, U] 这段区间里的所有真实用户文本消息，按原顺序
返回；找不到 B 时区间从 transcript 开头算起。这样话题消息和紧跟着排队的 SendMessage
会被一起收进同一轮，不止最后一条。

有 TG 入站（本轮范围内出现过 `[TG #` 前缀的用户文本）时，回推 Telegram 要 reply 引用
对应的原始用户消息：路由侧（tg_topic_route.py）投递成功后已把 {message_id, ts} 记进
该 pane 的 inbox 状态文件（tg_topic_common.inbox_append），这里按「本轮最后一条 TG
用户消息在 transcript 里的 timestamp + 5 秒容差」（拿不到 timestamp 就退化成当前时间）
取 inbox 里 ts 不晚于这个界限的最后一条 message_id 作引用目标，并消费掉这些条目（更晚
的——下一轮才到的——留着不动，见 tg_topic_common.inbox_consume）。非 TG 触发的轮次
（DONE/BLOCKED 等）不查、不动 inbox 文件，reply_parameters 也不带。

台账走 subprocess 调 tasks.py（不 import 台账模块）；共用逻辑从 tower_app.features.notify.tg 取（入口已把仓库根放进 sys.path）。
恒 exit 0、不向 stdout/stderr 输出；任何失败只写一行到 .local/tg-topic-push.log
（不含 token、不含正文，TOWER_TG_PUSH_LOG 可覆盖，调用时读，不在 import 时钉死）。

台账查找/发送逻辑在 tower_app/features/notify/tg/tg_topic_common.py（文件行数超 300 拆出去的），这里只留
transcript 解析、推送闸门、两种入口(main/cli_main)。仍 `import subprocess`——虽然
本文件不直接调用，但测试用 mock.patch.object(push.subprocess, "run", ...) 打的是
subprocess 模块本身（与 common.py 共享同一模块对象），少这行 import 会没有该属性。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import json, os, subprocess, sys, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "central-hub" / "scripts"))
from tower_app.features.web.core import fail_log
from tower_plugins.telegram.tg_topic_common import TASKS_PY, CTX_PY, MAX_LEN, TIMEOUT_TOTAL, _load_token, _find_task, _ctx_line, _build_message, _send, _log, inbox_consume
from tower_plugins.telegram.tg_turn import _read_records, _find_last_real_user, _current_turn_user_records
from tg_bark import notify_task  # noqa: E402
from tower_app import local_config  # noqa: E402
import tower_plugins.telegram.tg_topic_codex as tg_topic_codex  # noqa: E402  Codex Stop hook 分支;同 tg_topic_common 单向 import

MARKERS = ("DONE", "BLOCKED", "PLAN", "REPORT")
PENDING_PHRASES = ("等拍板", "待拍板")
INBOX_TS_TOLERANCE = 5  # 秒，本轮最后一条 TG 用户消息的 timestamp 容差
_START = time.monotonic()  # 进程起跑，近似本次 Stop hook 调用起点；给 _send 算 deadline 用


def _current_turn_assistant_text(transcript_path):
    """本轮(最后一条真实用户消息之后)的主线 assistant 文本拼接；本轮没有文本
    (空轮/纯 tool_use，Stop 抢先于文本产出触发)返回空串，不回溯拼上一轮的旧文本。"""
    records = _read_records(transcript_path)
    boundary, _ = _find_last_real_user(records)
    texts = []
    for d in records[boundary + 1:]:
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        content = (d.get("message") or {}).get("content") or []
        texts.extend(b.get("text", "") for b in content
                     if isinstance(b, dict) and b.get("type") == "text")
    return "".join(texts).strip()


def _push_mode():
    return os.environ.get("TOWER_TG_PUSH_MODE") or "all"


def _has_marker(text):
    """独立行以 DONE/BLOCKED/PLAN/REPORT 开头，或含「等拍板」「待拍板」。"""
    for ln in text.splitlines():
        s = ln.strip()
        if any(s.startswith(m) for m in MARKERS):
            return True
    return any(p in text for p in PENDING_PHRASES)


def _should_push(transcript_path, text):
    """triggered 模式下的推送闸：本轮范围内任一真实用户文本以 `[TG #` 开头（话题
    入站触发——不止看最后一条，见文件头部注释），或本轮文本带完成/拍板标记。"""
    if _push_mode() != "triggered":
        return True
    turn = _current_turn_user_records(_read_records(transcript_path))
    if any(t.startswith("[TG #") for _, t in turn):
        return True
    return _has_marker(text)


def _parse_ts(ts_str):
    """transcript 记录顶层 `timestamp` 字段（ISO8601，如 2026-08-12T03:19:10.607Z）
    转 epoch 秒；解析失败/为空返回 None。"""
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _reply_target(pane, records):
    """本轮有 TG 入站时，从该 pane 的 inbox 状态文件取引用目标并消费掉；非 TG 轮
    返回 None，不碰 inbox 文件。任何异常都吞掉返回 None——绝不能因为这一步挡发送。"""
    try:
        turn = _current_turn_user_records(records)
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


def push_text(pane, text, session=None, transcript=None, cwd=None, turn_id=None):
    """核心推送，供 Stop hook 和 CLI 两种入口共用：按 pane（退 session）查未关
    任务→topic，不带 `#id 标题`（话题即该会话），截断，sendMessage。有 transcript 才拼状态行（模型 ·
    effort · 文件夹，cwd 缺省退 os.getcwd()）、才查是否要 reply 引用 TG 原消息（见
    _reply_target / tg_topic_codex.codex_reply_target）。sendMessage 失败（URLError/
    超时/5xx/429）_send 内部按 RETRY_DELAYS 退避重试，deadline 压在 _START+TIMEOUT_TOTAL
    内不逼近 hook 超时；重试仍失败只记日志，不额外推 Bark（2026-09-14 用户定：8s 预算太
    紧，几乎吃不满重试，网络一抖就报警会变骚扰）。恒不抛异常；无任务/无 topic/无 token
    一律静默返回（失败已写日志）。turn_id 只有 Codex 分支用得到。"""
    task = _find_task(session or "", pane)
    if not task:
        return
    topic = task.get("topic")
    if not topic:
        return

    ctx_line = _ctx_line(transcript, cwd) if transcript else ""
    # inbox 状态文件按台账里的 pane 建，不用调用方传入的原始 pane（HERDR_PANE_ID 缺失时
    # 那个是 None，真正命中的 pane 只在解析出的 task 里）。Codex rollout 与 Claude
    # transcript 是两种 jsonl 格式（rollout 首行 type=="session_meta"），分支处理。
    reply_to = None
    if transcript:
        records = _read_records(transcript)
        if records and records[0].get("type") == "session_meta":
            reply_to = tg_topic_codex.codex_reply_target(records, turn_id, task.get("pane"))
        else:
            reply_to = _reply_target(task.get("pane"), records)
    message = _build_message(task, text, ctx_line)

    try:  # 每条真正发出去的话题消息都推 Bark；notify_task 本身也吞异常，这里是双保险
        notify_task(task, text)
    except Exception:
        fail_log.note()

    token = _load_token()
    if not token:
        _log(task.get("id"), RuntimeError("no token"))
        return

    chat = local_config.get("TOWER_TG_CHAT")
    if not chat:  # 未配置话题群：Stop hook 静默跳过，只记一行日志
        _log(task.get("id"), RuntimeError("no TOWER_TG_CHAT"))
        return
    try:
        _send(token, chat, topic, message, reply_to=reply_to, deadline=_START + TIMEOUT_TOTAL)
    except Exception as e:
        # 2026-09-14 用户定：重试仍失败不再额外推 Bark——Stop hook 8s 预算太紧，
        # 第一次请求一超时基本就没机会吃满重试，网络一抖就报警，变成骚扰通知。
        # 退回到只记日志（原有行为），手动查 .local/tg-topic-push.log。
        _log(task.get("id"), e)


def main():
    """Stop hook 模式：stdin 是 hook JSON，text 取自 transcript。"""
    try:
        data = json.load(sys.stdin)
    except Exception:
        return

    session_id = data.get("session_id") or ""
    text = (data.get("last_assistant_message") or "").strip()
    if not text:
        text = _current_turn_assistant_text(data.get("transcript_path"))
    if not text:
        return

    if not _should_push(data.get("transcript_path"), text):
        return

    push_text(os.environ.get("HERDR_PANE_ID"), text, session=session_id,
              transcript=data.get("transcript_path"), cwd=data.get("cwd"))


def cli_main(argv):
    """CLI 模式：`tg_topic_push.py --pane <pane_id> [--transcript <path>]`，
    正文从 stdin 读，供非 Claude 会话（如 Codex pane 的 notify 钩子）复用同一套推送。"""
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--pane", required=True)
    parser.add_argument("--transcript", default=None)
    args = parser.parse_args(argv)
    text = sys.stdin.read().strip()
    if not text:
        return
    push_text(args.pane, text, transcript=args.transcript)


def _dispatch(argv):
    """无参数走 Stop hook 模式(Claude)；argv 含 `--runtime codex` 走 Codex Stop hook
    模式；其余有参数走 CLI 模式（要求 `--pane`）。恒 exit 0。"""
    try:
        if "--runtime" in argv and "codex" in argv:
            tg_topic_codex.codex_main(push_text, _push_mode(), _has_marker)
        elif argv:
            cli_main(argv)
        else:
            main()
    except Exception:
        fail_log.note()


if __name__ == "__main__":
    fail_log.watch()
    _dispatch(sys.argv[1:])
