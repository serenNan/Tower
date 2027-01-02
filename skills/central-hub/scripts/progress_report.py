#!/usr/bin/env python3
"""progress_report.py — Stop hook：把业务项目会话这一轮的进度写进
`<项目根>/.local/progress.json`，供总管一条命令读全景。

流程：从 stdin 的 hook JSON 里拿 transcript_path，解析出最后一条 assistant 消息，
取正文首行（截 60 字）当 `last_action`，正文里若有独立行 `AWAITING: <内容>`
（`<内容>` 为「无」记空串）当 `awaiting`。再用 `session_id` 去 Tower 主仓库的
`tower_app.tasks list` 台账里找 `session` 字段匹配的任务——命中就用台账的
`state`（真源，`state_source="ledger"`）；没命中（多数任务不填 session，
属预期）就按 `awaiting`/`BLOCKED` 关键词推断（`state_source="inferred"`），
绝不为了凑结果退化用别的字段模糊匹配。

台账走 subprocess 调 tasks.py（台账唯一写入口，见 Tower AGENTS.md）；本文件不 import tower_app。
路径常量（TOWER_REPO）调用时读环境变量，不在 import 时算。并发写入用独立
`<path>.lock` 文件 flock 排他锁 + tempfile/os.replace 原子写，绝不锁 progress.json
本身（原子写会换 inode，锁旧 inode 没用）。恒 exit 0，任何失败只打一行 stderr
方便调试，不阻断用户会话。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
from tower_app.features.web.core import safe_save  # noqa: E402
import fcntl, json, os, re, subprocess, sys
from datetime import datetime
from pathlib import Path

AWAITING_RE = re.compile(r"^AWAITING:\s*(.*)$", re.MULTILINE)


def _last_assistant_text(transcript_path):
    """读 transcript 尾部 256KB，取最后一条 type=="assistant" 消息的正文
    （content 列表里所有 type=="text" 的 text 字段直接拼接，保留内部换行）。
    整个 transcript 里没找到任何 assistant 消息返回 None（调用方应跳过本轮，
    不能拿它去覆盖已有记录——多轮 Stop 触发时前一次可能读到 transcript 还没
    flush 完整的半成品，写空值会冲掉后一次读到的正确内容）；
    找到了 assistant 消息但它只有 tool_use、没有文字块，返回空串 ""（这是
    真实状态，不是读取失败，允许覆盖）。"""
    text = None
    with open(transcript_path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        start = max(0, size - 262144)
        f.seek(start)
        chunk = f.read().decode("utf-8", "replace")
    lines = chunk.split("\n")
    if start > 0:
        lines = lines[1:]  # 真从中间读起时首行可能被截断；从文件头读起则不用丢
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") != "assistant":
            continue
        content = (d.get("message") or {}).get("content")
        if not isinstance(content, list):
            text = ""
            continue
        parts = [x.get("text", "") for x in content
                 if isinstance(x, dict) and x.get("type") == "text"]
        text = "".join(parts)
    return text


def _last_action(text):
    """正文第一行，压平空白，截断到 60 字符。"""
    first = text.split("\n", 1)[0]
    return " ".join(first.split())[:60]


def _awaiting(text):
    """搜整条正文找 `AWAITING: <内容>` 行；内容是「无」或找不到都记空串。"""
    m = AWAITING_RE.search(text)
    if not m:
        return ""
    content = m.group(1).strip()
    return "" if content == "无" else content


def _tower_repo():
    return os.environ.get("TOWER_REPO") or str(Path(__file__).resolve().parents[3]).split("/.claude/worktrees/")[0]


def _find_task(session_id):
    """调 `python3 -m tower_app.tasks list`（cwd=Tower 主仓库根，worktree 里没有
    .local/tasks.json）找 session 字段等于 session_id 的任务。多数任务 session 是
    空串，匹配不到是预期情况，不退化用别的字段模糊匹配。失败/session_id 为空
    返回 None。"""
    if not session_id:
        return None
    out = subprocess.run(
        ["python3", "-m", "tower_app.tasks", "list"],
        cwd=_tower_repo(), capture_output=True, text=True, timeout=10, check=True,
    ).stdout
    tasks = json.loads(out)
    for t in tasks:
        if t.get("session") == session_id:
            return t
    return None


def _resolve_state(task, last_action_text):
    """台账命中：state 原样取自台账，state_source="ledger"。没命中：按
    awaiting/BLOCKED 推断，state_source="inferred"。"""
    if task is not None:
        return task.get("state"), "ledger"
    if _awaiting(last_action_text):
        return "awaiting", "inferred"
    if "BLOCKED" in last_action_text:
        return "blocked", "inferred"
    return "running", "inferred"


def _progress_path(cwd):
    return os.path.join(cwd, ".local", "progress.json")


def _write_entry(path, session_id, entry):
    """独立 `<path>.lock` 文件 flock 排他锁，锁住「读整份 JSON -> 改 -> 原子
    写回」临界区，绝不锁 progress.json 本身（照 tg_topic_common._inbox_rw 惯例）。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a+", encoding="utf-8") as lockf:
        fcntl.flock(lockf, fcntl.LOCK_EX)
        try:
            data = {"sessions": {}}
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict) and isinstance(loaded.get("sessions"), dict):
                        data = loaded
                except (OSError, ValueError):
                    pass
            data["sessions"][session_id] = entry
            safe_save.write(path, json.dumps(data, ensure_ascii=False, indent=2))
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)


def main():
    try:
        hook_data = json.load(sys.stdin)
        session_id = hook_data["session_id"]
        transcript_path = hook_data["transcript_path"]
        cwd = hook_data["cwd"]

        # hook payload 自带 last_assistant_message 字段（实测发现，官方摸底
        # 文档没提到）——这是 Stop 触发那一刻的权威同步数据，优先用它。
        # transcript 文件在 Stop 触发瞬间可能还没 flush 完最后一条 assistant
        # 记录（实测：hook 触发那刻读文件确实读不到，几秒后重读就有了），
        # 解析 transcript 只作退路（老版本 Claude Code 可能没有这个字段）。
        text = hook_data.get("last_assistant_message")
        if text is None:
            text = _last_assistant_text(transcript_path)
        if text is None:
            return  # 两条路都没读到 assistant 消息，跳过本轮不覆盖
        last_action = _last_action(text)
        awaiting = _awaiting(text)

        task = _find_task(session_id)
        state, state_source = _resolve_state(task, text)

        entry = {
            "session_id": session_id,
            "task_id": task.get("id") if task else None,
            "title": task.get("title") if task else None,
            "state": state,
            "state_source": state_source,
            "last_action": last_action,
            "awaiting": awaiting,
            "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        _write_entry(_progress_path(cwd), session_id, entry)
    except Exception as e:
        print(f"progress_report.py: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
