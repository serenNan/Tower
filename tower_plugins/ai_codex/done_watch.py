#!/usr/bin/env python3
"""用法：PostToolUse(Bash) 异步 hook，从 stdin 读 JSON；Codex 结束后以退出码 2 唤醒 Claude。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re
import shlex
import signal
import subprocess


def parse_prompted(command, response):
    match = re.search(r"herdr\s+agent\s+prompt\b", command or "")
    if not match or re.search(r"--wait\b", command):
        return None
    try:
        data = response.get("stdout", response) if isinstance(response, dict) else response
        data = json.loads(data) if isinstance(data, str) else data
    except ValueError:
        data = None
    name, pane = None, ""
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        result = data["result"]
        agent = result.get("agent")
        if result.get("type") not in (None, "agent_prompted"):
            return None
        if isinstance(agent, dict):
            if agent.get("agent") not in (None, "codex"):
                return None
            if result.get("type") == "agent_prompted" and agent.get("agent") == "codex":
                name, pane = agent.get("name"), agent.get("pane_id") or ""
    if not name:
        try:
            name = next((word for word in shlex.split(command[match.end():])
                         if not word.startswith("-")), "")
        except ValueError:
            return None
        pane = ""
    return (name, pane) if isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) else None


def agent_call(name, herdr, action, *options, timeout=10):
    try:
        out = subprocess.run([herdr, "agent", action, name, *options],
                             capture_output=True, text=True, timeout=timeout + 5)
        data = json.loads(out.stdout or out.stderr)
        if out.returncode:
            return None, data.get("error", {}).get("code") or f"herdr 退出码 {out.returncode}"
        agent = data["result"]["agent"]
        return (agent, "") if isinstance(agent, dict) else (None, "herdr 响应缺少 agent")
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return None, f"herdr 调用失败：{exc}"


def wait_for(name, herdr):
    agent, error = agent_call(name, herdr, "wait", "--until", "working", "--timeout", "20000", timeout=20)
    if error == "timeout":
        agent, error = agent_call(name, herdr, "get")
        if not error and agent.get("agent_status") != "working":
            return agent.get("agent_status"), "未开工"
    if error:
        return None, error
    agent, error = agent_call(name, herdr, "wait", "--until", "idle", "--until", "done",
                              "--until", "blocked", "--timeout", "3600000", timeout=3600)
    if error == "timeout":
        agent, error = agent_call(name, herdr, "get")
        return (None, error) if error else (agent.get("agent_status", "unknown"), "超时")
    return (None, error) if error else (agent.get("agent_status"), "")


@contextmanager
def watch_pid(name):
    path = Path(os.environ.get("TMPDIR") or "/tmp") / "codex-done-watch" / f"{name}.pid"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                old_pid = int(path.read_text())
            except (FileNotFoundError, ValueError):
                old_pid = 0
            if old_pid > 0 and old_pid != os.getpid():
                old = subprocess.run(["ps", "-p", str(old_pid), "-o", "command="],
                                     capture_output=True, text=True, timeout=5)
                if old.returncode == 0 and "codex_done_watch.py" in old.stdout:
                    try:
                        os.kill(old_pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
            path.write_text(str(os.getpid()))
            fcntl.flock(lock, fcntl.LOCK_UN)
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                if path.read_text() == str(os.getpid()):
                    path.unlink()
            except FileNotFoundError:
                pass


def stop(signum, frame):
    raise SystemExit(0)


def main():
    try:
        data = json.load(sys.stdin)
        prompted = parse_prompted((data.get("tool_input") or {}).get("command", ""), data.get("tool_response"))
    except (ValueError, TypeError, AttributeError):
        return 0
    if not prompted:
        return 0
    name, pane = prompted
    herdr = os.environ.get("HERDR_BIN_PATH", os.path.expanduser("~/.local/bin/herdr"))
    previous = signal.signal(signal.SIGTERM, stop)
    try:
        if not pane:
            agent, error = agent_call(name, herdr, "get")
            if error:
                raise RuntimeError(error)
            if agent.get("agent") != "codex":
                return 0
            pane = agent.get("pane_id")
            if not pane:
                raise RuntimeError("herdr 响应缺少 pane_id")
        with watch_pid(name):
            status, reason = wait_for(name, herdr)
        subject = f"Codex {name}（pane {pane}）"
        if reason == "未开工":
            message = f"{subject}20 秒内没进入 working，可能没收到任务或 prompt 被拒，请核对。"
        elif reason == "超时":
            message = f"Codex {name} 守望超时（1 小时），状态仍是 {status}。"
        elif reason:
            message = f"{subject}守望失败：{reason}，请核对派活结果。"
        elif status == "blocked":
            message = f"{subject}卡在等批准/提问（blocked），不是完成。先 herdr pane read {pane} --source visible 看它要什么。"
        elif status in ("done", "idle"):
            message = f"{subject}已完成。下一步：herdr pane read {pane} --source recent 看尾部，审结果，合格就 herdr pane close {pane}。"
        else:
            message = f"{subject}返回了未识别状态 {status}，请核对。"
    except Exception as exc:
        message = f"Codex {name}（pane {pane or '未知'}）守望失败：{exc}，请核对派活结果。"
    finally:
        signal.signal(signal.SIGTERM, previous)
    print(" ".join(message.split()), file=sys.stderr)
    return 2


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
