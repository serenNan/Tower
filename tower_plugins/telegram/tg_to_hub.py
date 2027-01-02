#!/usr/bin/env python3
"""tg_to_hub.py —— 任务话题会话自己识别出「这条是全局指令」时，把原文转交总管。

用法: tg_to_hub.py <task_id> <text|->        （text 为 "-" 时从 stdin 读原文）

三件事，互不阻塞：
  a) Bot API 直发群 General（不带 message_thread_id，纯文本）——群里留痕，人能看到
  b) `herdr agent prompt central-hub "..."` 投递给总管 pane——真正让调度台收到
     （bot 自己发的消息不会作为 update 回调度台，所以不能只靠 a）
  c) 追加一行到 .local/hub-inbox.md 兜底留档——herdr 失败也不丢

herdr 失败不影响 a 和 c；三件事各自 try/except，最后打印一行结果，不含 token。
a 成功时额外推一条 Bark（2026-09-13 用户定：TG 每条都推），标题「总管」，
正文是发到 General 的那条消息全文；tg_bark.notify 恒不抛异常，失败不影响上面三件事。
台账走 subprocess 调 tasks.py（台账唯一写入口，见 Tower AGENTS.md）；本文件不 import tower_app。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from tower_app.features.web.core import fail_log
from tower_app import local_config

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "skills" / "central-hub" / "scripts"))
DEFAULT_ENV = os.path.expanduser("~/.claude/channels/telegram/.env")
DEFAULT_HUB_AGENT = "central-hub"
SEND_TIMEOUT = 10
HERDR_TIMEOUT = 5


def _load_token():
    """TELEGRAM_BOT_TOKEN 环境变量优先，否则读 .env（TOWER_TG_ENV 可覆盖，调用时读）。"""
    env_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if env_token:
        return env_token
    path = os.environ.get("TOWER_TG_ENV") or DEFAULT_ENV
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("TELEGRAM_BOT_TOKEN="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return None


def _chat():
    return local_config.get("TOWER_TG_CHAT")


def _hub_agent():
    return os.environ.get("TOWER_HUB_AGENT") or DEFAULT_HUB_AGENT


def _inbox_path():
    return Path(os.environ.get("TOWER_HUB_INBOX") or REPO_ROOT / ".local" / "hub-inbox.md")


def send_general(task_id, text):
    """发到群 General（无 message_thread_id）。返回 (ok, err)。"""
    token = _load_token()
    if not token:
        return False, "no token"
    if not _chat():
        return False, "TOWER_TG_CHAT 未配置（写进 .local/tower.env）"
    data = urllib.parse.urlencode({
        "chat_id": _chat(),
        "text": f"来自 #{task_id} 话题的转交：{text}",
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=SEND_TIMEOUT) as resp:
            resp.read()
        return True, None
    except Exception as e:
        return False, type(e).__name__


def _notify_bark(task_id, text):
    """a) 发到 General 成功后额外推 Bark；整段吞异常，绝不影响转交结果。"""
    try:
        import tg_bark
        tg_bark.notify("总管", f"来自 #{task_id} 话题的转交：{text}")
    except Exception:
        fail_log.note()


def deliver_hub(task_id, text):
    """`herdr agent prompt central-hub "[转交 #<id>] <text>"`。返回 (ok, err)。"""
    prompt = f"[转交 #{task_id}] {text}"
    try:
        r = subprocess.run(
            ["herdr", "agent", "prompt", _hub_agent(), prompt],
            capture_output=True, text=True, timeout=HERDR_TIMEOUT,
        )
    except Exception as e:
        return False, type(e).__name__
    if r.returncode != 0:
        return False, "herdr non-zero"
    return True, None


def write_inbox(task_id, text):
    """兜底留档，任何失败都吞掉——不能因为写日志失败而让调用者以为转交没发生。"""
    try:
        p = _inbox_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        flat_text = text.replace("\n", " ")
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"- {ts} #{task_id}: {flat_text}\n")
    except Exception:
        fail_log.note()


def main():
    if len(sys.argv) < 3:
        print("用法: tg_to_hub.py <task_id> <text|->", file=sys.stderr)
        sys.exit(2)
    task_id, text = sys.argv[1], sys.argv[2]
    if text == "-":
        text = sys.stdin.read().strip()

    general_ok, general_err = send_general(task_id, text)
    if general_ok:
        _notify_bark(task_id, text)
    hub_ok, hub_err = deliver_hub(task_id, text)
    write_inbox(task_id, text)

    if general_ok and hub_ok:
        print("ok")
    else:
        parts = []
        if not general_ok:
            parts.append(f"general失败:{general_err}")
        if not hub_ok:
            parts.append(f"hub失败:{hub_err}")
        print("部分失败: " + "，".join(parts) + "（已写留档）")


if __name__ == "__main__":
    fail_log.watch()
    main()
