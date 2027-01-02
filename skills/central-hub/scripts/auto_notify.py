#!/usr/bin/env python3
"""会话空闲时把最后一段文本里的 NOTIFY 行自动发出。

由 opencode 的 session.idle 钩子调用，stdin 收 JSON：
{"session_id": ..., "text": ..., "pane_id": ..., "cwd": ...}
也由 Codex 全局 Stop hook 以 `--detach` 调用：正文取 last_assistant_message，
解析到 NOTIFY 后交给脱离会话的后台子进程发送，hook 本身立即返回。

NOTIFY 行格式：NOTIFY: <收件人> <内容>
- 收件人用完整 session id 或唯一别名
- 内容取该行剩余部分，不跨行
- 同一轮重复写同一行只发一次（幂等键 = sid + 收件人 + 内容哈希 + 「本轮」标记）；
  不同轮写相同内容各发一次。本轮标记按序取：hook 给的 turn_id（Codex）> transcript
  最后一条 assistant 消息的 uuid/id（Claude）> transcript 文件字节数（偏移）> 当前分钟桶
- 父通知：本轮本会话已用 msg.py say 手发给父会话（$TMPDIR/tower-say/<pane>.jsonl 里有
  晚于本轮起点的标记）就不再追加，避免同一条结果推两遍；这个判断只在 --detach 的父进程里
  算一次，结果随 stdin 的 skip_parent_notice 交给后台子进程（子进程没有 transcript，重算会漂）
异常一律退出 0（写 .local/auto-notify.log），绝不打断会话。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import hashlib
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import fail_log
from tower_app.features.notify.reminders.auto_notify_transcript import last_assistant_text, text_of  # noqa: F401  旧名字仍从本模块取

MAX_INPUT = 1_000_000
NOTIFY_RE = re.compile(r"(?m)^[ \t]*NOTIFY:[ \t]*(\S+)[ \t]+(.+?)[ \t]*$")
SEND_SCRIPT = Path(__file__).resolve().parent / "agent_message_notify_send.py"
LOG_PATH = Path(__file__).resolve().parents[3] / ".local" / "auto-notify.log"


COMMAND_PREFIXES = ("!", "/")


def strip_fenced(text):
    """去掉 ``` 围栏代码块，避免把示例里的 NOTIFY 当指令发出去。"""
    kept = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            kept.append(line)
    return "\n".join(kept)


def parse_notify(text):
    """按出现顺序返回 [(收件人, 内容)]，同一 (收件人, 内容) 只保留一次。"""
    if not isinstance(text, str):
        return []
    seen = set()
    found = []
    for match in NOTIFY_RE.finditer(strip_fenced(text)):
        target = match.group(1).strip()
        body = match.group(2).strip()
        if not target or not body:
            continue
        if body.startswith(COMMAND_PREFIXES):
            continue
        key = (target, body)
        if key in seen:
            continue
        seen.add(key)
        found.append(key)
    return found


def idempotency_key(session_id, target, body, turn=""):
    seed = f"{session_id}\0{target}\0{body}" + (f"\0{turn}" if turn else "")
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"auto-notify-{digest[:40]}"


def _send_once(target, payload, env):
    """发一次，返回 (结果或 None, 错误文本)；不抛。"""
    python = os.environ.get("TOWER_PYTHON") or sys.executable
    try:
        result = subprocess.run(
            [python, str(SEND_SCRIPT)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True, text=True, timeout=30, env=env,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return None, f"{type(error).__name__}: {str(error)[:200]}"
    if result.returncode:
        return None, f"发给 {target} 失败：{result.stdout.strip()[:200]}"
    try:
        return json.loads(result.stdout), ""
    except ValueError:
        return None, ""  # 发成功但回执不是 JSON：按原行为返回 None，不重试


def send(entry, session_id, repo, env=None, turn="", retry_delay=2.0):
    """调发送子脚本；留痕一行，失败对同一收件人重试 1 次；失败不影响后续条目。"""
    target, body = entry
    payload = {
        "session_id": session_id,
        "to": target,
        "text": body,
        "idempotency_key": idempotency_key(session_id, target, body, turn),
        "repo": repo,
    }
    result, error = _send_once(target, payload, env)
    if error:
        log_line(f"FAIL {session_id} -> {target} {error}")
        time.sleep(retry_delay)
        result, error = _send_once(target, payload, env)
        if error:
            log_line(f"RETRY-FAIL {session_id} -> {target} {error}")
            return None
        log_line(f"RETRY-OK {session_id} -> {target} {body[:40]!r}")
        return result
    log_line(f"OK {session_id} -> {target} {body[:40]!r}")
    return result


LOG_MAX_BYTES = 1_000_000


def trim_log(path):
    """超过 1MB 就截掉前半（对齐到整行）。"""
    if path.stat().st_size <= LOG_MAX_BYTES:
        return
    data = path.read_bytes()
    tail = data[len(data) // 2:]
    path.write_bytes(tail[tail.find(b"\n") + 1:])


def log_line(text):
    """留痕一行，日志本身出错也吞掉。"""
    try:
        path = Path(os.environ.get("TOWER_AUTO_NOTIFY_LOG") or LOG_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            trim_log(path)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%F %T')} {text.replace(chr(10), ' ')}\n")
    except OSError:
        pass


def log_error(error):
    """只记一行，日志本身出错也吞掉。"""
    try:
        path = Path(os.environ.get("TOWER_AUTO_NOTIFY_LOG") or LOG_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%F %T')} {type(error).__name__}: {str(error)[:300]}\n")
    except OSError:
        pass


def messages_db(repo):
    """消息库路径：环境变量 > 工作目录自己的库（存在才用）> 本脚本所在仓库的库。

    子会话常在别的仓库干活，那里没有消息库，不能跟着它的工作目录走。
    """
    override = os.environ.get("TOWER_AGENT_MESSAGES_DB")
    if override:
        return Path(override)
    name = Path(".local") / "agent-messages.sqlite3"
    if repo and (Path(repo) / name).is_file():
        return Path(repo) / name
    return Path(__file__).resolve().parents[3] / name


def pane_parent(db, session_id):
    """按 pane 登记的父会话：登记有效，且那个 pane 里仍是本会话（或登记时还没有会话 id）。"""
    row = db.execute("SELECT pane FROM agents WHERE session_id=?", (session_id,)).fetchone()
    own = bool(row and row[0] and str(row[0]).strip())
    pane = (row[0] if own else os.environ.get("HERDR_PANE_ID") or "").strip()
    if not pane:
        return None, False
    row = db.execute("SELECT parent_session,child_anchor FROM agent_pane_parents "
                     "WHERE child_pane=? AND invalid_reason=''", (pane,)).fetchone()
    if not row:
        return None, False
    try:
        anchor = json.loads(row[1] or "{}")
    except ValueError:
        return None, False
    owner = anchor.get("session_id") if isinstance(anchor, dict) else None
    if owner not in (None, "", session_id):
        return None, False
    # 确认是 pane 里的执行者本人：anchor 会话号匹配，或 agents 表里它自己有 pane；
    # 只靠 env 回落 pane 且 anchor 没会话号时，可能是同 pane 的内置 subagent，不算
    return row[0], bool(owner or own)


def parent_of(session_id, repo):
    """只读查父会话 id：先 agent_parents（按会话），再 agent_pane_parents（按 pane）；查不到返回 None。"""
    return parent_lookup(session_id, repo)[0]


def parent_lookup(session_id, repo):
    """返回 (父会话 id 或 None, 层级 "session"/"pane"/"pane-env"/None)；pane-env 是未确认身份的 pane 级。"""
    import sqlite3
    path = messages_db(repo)
    if not path.is_file():
        return None, None
    level = "session"
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            row = db.execute("SELECT parent_session FROM agent_parents WHERE child_session=?",
                             (session_id,)).fetchone()
            parent = row[0] if row else None
            if not isinstance(parent, str) or not parent.strip():
                parent, strong = pane_parent(db, session_id)
                level = "pane" if strong else "pane-env"
        finally:
            db.close()
    except sqlite3.Error as error:
        log_error(error)
        return None, None
    if not isinstance(parent, str) or not parent.strip():
        return None, None
    parent = parent.strip()
    return (None, None) if parent == session_id else (parent, level)


NOTICE_LIMIT = 600
MARK_DIR = "tower-say"
TURN_START_WINDOW = 256_000
TURN_START_FALLBACK = 30 * 60  # 读不到 transcript 时间时按「最近 30 分钟内」算本轮


def agent_pane_of(session_id, repo):
    """该 session 当前对应的 pane：先 agents 表，再 hook 进程的 HERDR_PANE_ID。"""
    import sqlite3
    path = messages_db(repo)
    if path.is_file():
        try:
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
            try:
                row = db.execute("SELECT pane FROM agents WHERE session_id=?", (session_id,)).fetchone()
            finally:
                db.close()
            if row and isinstance(row[0], str) and row[0].strip():
                return row[0].strip()
        except sqlite3.Error:
            fail_log.note()
    return (os.environ.get("HERDR_PANE_ID") or "").strip() or None


def _parse_time(value):
    """transcript 里的时间：ISO 串（Z 结尾或带偏移）或 epoch 秒/毫秒；认不出返回 None。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) / (1000 if value > 1e11 else 1)
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return None


def _plain_text(content):
    """用户消息里的纯文本：字符串原样，列表只取 text/input_text 块（工具结果、图片不算）。"""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(block["text"] for block in content
                     if isinstance(block, dict) and block.get("type") in ("text", "input_text")
                     and isinstance(block.get("text"), str))


# 宿主注入的上下文（AGENTS.md/环境说明/系统提示），不是用户在说话的轮次开头
INJECTED_PREFIXES = ("<INSTRUCTIONS>", "# AGENTS.md", "<user_instructions>",
                     "<environment_context>", "<system")


def _is_user(row):
    """这行是不是「用户真的发了任务」。

    Claude 用 type=user，pi 用 type=message + message.role，Codex rollout 用
    response_item.payload.role + type=message。工具结果在 Claude/pi 里也是 user 行，
    注入的 AGENTS.md/环境说明也是：两类都排除，否则本轮起点会漂到工具调用之后。
    """
    if row.get("isCompactSummary"):  # 压缩摘要是 CLI 写的 user 行，不是用户发了任务
        return False
    if row.get("source") == "USER_EXPLICIT" and row.get("type") == "USER_INPUT":
        content = row.get("content")
    elif row.get("type") == "response_item":
        payload = row.get("payload")
        if not isinstance(payload, dict) or payload.get("role") != "user":
            return False
        if payload.get("type") not in (None, "message"):
            return False
        content = payload.get("content")
    else:
        message = row.get("message")
        if row.get("type") == "user":
            content = message.get("content") if isinstance(message, dict) else row.get("content")
        elif isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
        else:
            return False
    text = _plain_text(content).strip()
    return bool(text) and not text.startswith(INJECTED_PREFIXES)



def turn_start(payload):
    """本轮起点：transcript 里最后一条 user 消息的时间。

    拿不到时退成「距今 TURN_START_FALLBACK」，而不是此刻：auto_notify 跑在本轮末尾，
    此刻之后才写的标记不存在，用此刻会把同轮更早手发的标记全判成过期，去重就永远不生效。
    """
    path = Path(payload["transcript_path"]) if isinstance(payload.get("transcript_path"), str) else None
    if path and path.is_file():
        try:
            size = path.stat().st_size
            fd = os.open(path, os.O_RDONLY)
            try:
                os.lseek(fd, max(0, size - TURN_START_WINDOW), os.SEEK_SET)
                chunk = os.read(fd, TURN_START_WINDOW).decode("utf-8", "replace")
            finally:
                os.close(fd)
            for raw in reversed(chunk.splitlines()):
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(row, dict) or not _is_user(row):
                    continue
                stamp = _parse_time(row.get("timestamp") or row.get("created_at"))
                if stamp is not None:
                    return stamp
        except OSError:
            pass
    return time.time() - TURN_START_FALLBACK


def marked_for(sender_pane, parent, parent_pane, parent_name, since):
    """本轮 sender_pane 是否已手发给 parent（按 pane 或 herdr 名任一匹配）。异常一律当未命中。"""
    if not sender_pane:
        return False
    wanted = {v.strip() for v in (parent_pane, parent, parent_name) if isinstance(v, str) and v.strip()}
    try:
        path = Path(os.environ.get("TMPDIR") or "/tmp") / MARK_DIR / f"{sender_pane}.jsonl"
        if not path.is_file():
            return False
        for line in reversed(path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            stamp = row.get("ts")
            if not isinstance(stamp, (int, float)) or isinstance(stamp, bool):
                continue
            if stamp < since:
                continue  # 同一轮：早于本轮起点的标记不算
            target = row.get("target") if isinstance(row.get("target"), str) else ""
            pane = row.get("target_pane") if isinstance(row.get("target_pane"), str) else ""
            if target.strip() in wanted or pane.strip() in wanted:
                return True
    except (OSError, ValueError):
        return False
    return False


def runtime_of(session_id, repo):
    """只读查 agents 表拿 runtime；查不到返回 None。"""
    import sqlite3
    path = messages_db(repo)
    if not path.is_file():
        return None
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            row = db.execute("SELECT runtime FROM agents WHERE session_id=?", (session_id,)).fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        fail_log.note()
        return None
    return row[0] if row and isinstance(row[0], str) else None


def parent_notice(text):
    """子会话完成时给父会话的正文：截掉 AWAITING 之后的看板行，留末段摘要。"""
    body = strip_fenced(text if isinstance(text, str) else "").strip()
    if not body:
        return ""
    lines = [line.rstrip() for line in body.splitlines()]
    kept = []
    for line in lines:
        if line.lstrip().startswith("AWAITING:"):
            break
        kept.append(line)
    body = "\n".join(kept).strip()
    if not body:
        return ""
    return body[-NOTICE_LIMIT:]


def turn_marker(payload):
    """本轮标记，用于幂等键：同一轮重复调用得到同值，新一轮得到新值。"""
    turn_id = payload.get("turn_id")
    if isinstance(turn_id, str) and turn_id.strip():
        return f"turn:{turn_id.strip()}"
    path = Path(payload["transcript_path"]) if isinstance(payload.get("transcript_path"), str) else None
    if path and path.is_file():
        try:
            with path.open("rb") as fh:
                size = path.stat().st_size
                fh.seek(max(0, size - 256_000))
                tail = fh.read().decode("utf-8", "replace")
            last = ""
            for raw in tail.splitlines():
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if row.get("type") == "assistant":
                    message = row.get("message")
                    last = row.get("uuid") or (message.get("id") if isinstance(message, dict) else "") or last
                elif row.get("type") == "message" and isinstance(row.get("message"), dict) and row["message"].get("role") == "assistant":
                    last = row.get("id") or row["message"].get("id") or last
                elif row.get("source") == "MODEL" and row.get("type") == "PLANNER_RESPONSE" and isinstance(row.get("step_index"), int):
                    last = f"agy-{row['step_index']}"
            return f"msg:{last}" if last else f"size:{size}"
        except OSError:
            pass
    return "minute:" + time.strftime("%Y%m%d%H%M")


def manual_said(payload, parent):
    """本轮本会话是否已用 msg.py say 手发给 parent（算一次，父进程算完随 detach 传下去）。"""
    repo = payload.get("repo") or payload.get("cwd") or ""
    return marked_for(agent_pane_of(payload["session_id"], repo) or (payload.get("pane_id") or ""),
                      parent,
                      agent_pane_of(parent, repo),
                      (payload.get("parent_name") if isinstance(payload.get("parent_name"), str) else ""),
                      turn_start(payload))


def detach(session_id, text, repo, turn="", skip_parent_notice=None):
    """交给新会话组里的自身子进程发送，不等待；Codex 关掉 hook 也不影响它。

    skip_parent_notice 由父进程算好带下去：子进程 stdin 里没有 transcript_path，
    自己重算「本轮起点」会退成 30 分钟前，把上一轮的手发标记当成本轮，吐掉父通知。
    """
    python = os.environ.get("TOWER_PYTHON") or sys.executable
    child = subprocess.Popen([python, str(Path(__file__).resolve())], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, text=True)
    handed = {"session_id": session_id, "text": text, "repo": repo, "turn": turn}
    if isinstance(skip_parent_notice, bool):
        handed["skip_parent_notice"] = skip_parent_notice
    child.stdin.write(json.dumps(handed, ensure_ascii=False))
    child.stdin.close()


def kick_codex_todo(session_id, transcript):
    """Codex Stop hook：ds 模式下后台脱钩拉起实时面板写手。只认 ~/.codex 下的 transcript：
    Claude 的 Stop hook 也会进来，它由 board_status 拉起，这里不能再拉第二次。"""
    try:
        if isinstance(transcript, str) and "/.codex/" in transcript:
            from tower_app.features.web.core import mirror_plugins as plugins
            plugins.ask("progress.kick", session_id, transcript, "codex", default=False, safe=True)
    except Exception:
        fail_log.note()


def main(argv=None, stdin=None):
    stdin = sys.stdin if stdin is None else stdin
    try:
        raw = stdin.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            return 0
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        session_id = payload.get("session_id")
        if not isinstance(session_id, str) or not session_id.strip():
            return 0
        text = payload.get("text") or payload.get("last_assistant_message")
        session_id = session_id.strip()
        from tower_app.features.web.core import mirror_plugins as plugins
        if plugins.ask("session.private", session_id, default=False, off=True, safe=True):
            return 0  # 如语音前台的话只念给用户：带「确认执行吗」的句子送进上级会被当成指令
        repo = payload.get("repo") or payload.get("cwd") or ""
        kick_codex_todo(session_id, payload.get("transcript_path"))
        if not isinstance(text, str) or not text.strip():
            text = last_assistant_text(payload.get("transcript_path"))
        entries = parse_notify(text)
        notify_parent = payload.get("notify_parent", True)
        parent, level = parent_lookup(session_id, repo) if notify_parent is not False else (None, None)
        skip_parent = None  # None = 本进程没算（子进程且父进程没带）：看着像老的 payload，按旧逻辑自己算
        if parent and parent not in {target for target, _ in entries}:
            body = parent_notice(text)
            skip_parent = bool(runtime_of(session_id, repo) == "claude"
                               and runtime_of(parent, repo) == "claude"
                               and level != "pane")
            if body and not skip_parent:
                handed = payload.get("skip_parent_notice")
                skip_parent = handed if isinstance(handed, bool) else manual_said(payload, parent)
            if body and not skip_parent:
                entries = list(entries) + [(parent, body)]
        if not entries:
            return 0
        turn = payload.get("turn")  # detach 子进程沿用父进程算好的本轮标记
        if not isinstance(turn, str) or not turn:
            turn = turn_marker(payload)
        if "--detach" in (argv or ()):
            detach(session_id, text, repo, turn, skip_parent)
            return 0
        for entry in entries:
            send(entry, session_id, repo, turn=turn)
    except Exception as error:
        log_error(error)
        return 0
    return 0


if __name__ == "__main__":
    fail_log.watch()
    raise SystemExit(main(sys.argv[1:]))
