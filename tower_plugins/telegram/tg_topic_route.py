#!/usr/bin/env python3
"""tg_topic_route.py —— Telegram 话题消息路由：命中任务话题就直投对应 pane，
不命中/多条冲突/非文本/投递失败一律 reject，绝不外泄到调度台或其他会话。

台账只读本地 json 文件；共用的 inbox 逻辑取自 tower_app.features.notify.tg（入口已把仓库根放进 sys.path）。
stdin JSON {chat_id, thread_id, is_topic_message, text, has_media, media_path, caption,
media_kind} → stdout 一行 JSON {action, reaction, notice}。
media_path 非空即视为已下载成功（photo/document），拼进投递文本；has_media 为真但
media_path 为空视为下载失败，reject 提示重发。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import json
import subprocess
from pathlib import Path

from tower_plugins.telegram.tg_topic_common import inbox_append  # noqa: E402
from tower_plugins.telegram import tg_topic_wake  # noqa: E402
from tower_app import local_config  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def _tasks_file():
    return os.environ.get("TOWER_TASKS_FILE") or str(REPO_ROOT / ".local" / "tasks.json")


def _chat():
    """话题群号；未配置返回空串——route() 里没有消息会等于它，全部走 hub 老路径。"""
    return local_config.get("TOWER_TG_CHAT")


def load_tasks(path=None):
    """只读台账，坏文件/不存在一律当空列表——路由退化成 reject，不去动写入口。"""
    try:
        data = json.loads(Path(path or _tasks_file()).read_text(encoding="utf-8"))
        return data.get("tasks", []) if isinstance(data, dict) else []
    except (OSError, json.JSONDecodeError):
        return []


def route(msg, tasks, chat):
    """纯函数：只看 msg/tasks/chat，不碰网络、不碰 herdr。"""
    chat_id = msg.get("chat_id")
    thread_id = msg.get("thread_id")
    if not chat or str(chat_id) != str(chat) or not thread_id or not msg.get("is_topic_message"):
        return {"action": "hub"}

    def same_topic(t):
        try:
            return t.get("topic") is not None and int(t.get("topic")) == int(thread_id)
        except (TypeError, ValueError):
            return False

    matches = [t for t in tasks if same_topic(t) and str(t.get("state", "")) != "closed"]
    if len(matches) != 1 or not matches[0].get("pane"):
        return {"action": "reject", "notice": "本话题无在跑任务"}
    task = matches[0]
    pane = task.get("pane")

    shared = [
        t for t in tasks
        if t.get("id") != task.get("id") and t.get("pane") == pane
        and str(t.get("state", "")) != "closed"
        and t.get("topic") is not None and t.get("topic") != task.get("topic")
    ]
    if shared:
        return {"action": "reject", "notice": f"#{task.get('id')} 会话与其他话题共用，已拦截"}

    if msg.get("has_media"):
        media_path = msg.get("media_path")
        if not media_path:
            return {"action": "reject", "notice": f"#{task.get('id')} 图片没收下来，请重发"}
        caption = (msg.get("caption") or "").strip()
        label = "文件" if msg.get("media_kind") == "document" else "图片"
        text = f"{caption} [{label}: {media_path}]" if caption else f"[{label}: {media_path}]"
        return {"action": "direct", "task": task, "pane": pane, "text": text}

    if not (msg.get("text") or "").strip():
        return {"action": "reject", "notice": "话题暂只支持文本"}

    return {"action": "direct", "task": task, "pane": pane, "text": msg.get("text")}


def deliver(pane, task_id, text, timeout=5):
    """真投递，返回 (ok, failure_notice)。herdr 调用点，测试里 mock 掉。
    多行原文按 herdr 的 bracketed-paste 提交（粘贴整块 + 单独延迟回车），
    换行不会触发中途提交，原样传入不做处理。前缀固定 `[TG #<id>]`，沟通规则
    交给 UserPromptSubmit hook（tg_topic_ctx.py）按需注入，这里不再拼内容。"""
    prefix = f"[TG #{task_id}]"
    try:
        r = subprocess.run(
            ["herdr", "agent", "prompt", pane, f"{prefix} {text}"],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"#{task_id} 投递超时，请稍后重发"
    if r.returncode != 0:
        blob = (r.stdout or "") + (r.stderr or "")
        if "agent_blocked" in blob:
            return False, f"#{task_id} 会话在等确认，稍后重发"
        return False, f"#{task_id} 投递失败"
    return True, None


def resolve(msg, tasks, chat):
    """route + deliver 合一，main() 与测试的公共入口。投递成功后把这条 Telegram
    原始 message_id 记进该 pane 的 inbox 状态文件（push 侧回推时靠它 reply 引用原消息，
    见 tg_topic_common.inbox_append/inbox_consume）；没有 message_id（旧 server.ts
    补丁、字段缺失）就跳过，不影响投递本身。"""
    result = route(msg, tasks, chat)
    if result["action"] != "direct":
        reaction = "🤷" if result["action"] == "reject" else None
        return {"action": result["action"], "reaction": reaction, "notice": result.get("notice")}

    task, pane = result["task"], result["pane"]
    if tg_topic_wake.asleep(pane):
        ok = tg_topic_wake.start(pane, task.get("id"), task.get("topic"), f"[TG #{task.get('id')}] {result.get('text', '')}")
        notice = None if ok else f"#{task.get('id')} 会话在休眠，没叫起来，请稍后重发"
    else:
        ok, notice = deliver(pane, task.get("id"), result.get("text", ""))
    if not ok:
        return {"action": "reject", "reaction": "🤷", "notice": notice}
    message_id = msg.get("message_id")
    if message_id is not None:
        inbox_append(pane, message_id)
    return {"action": "direct", "reaction": None, "notice": None}


def main():
    try:
        msg = json.loads(sys.stdin.read())
        chat = _chat()
        looks_like_topic_msg = bool(chat) and str(msg.get("chat_id")) == str(chat) and bool(msg.get("thread_id")) \
            and bool(msg.get("is_topic_message"))
        out = resolve(msg, load_tasks(), chat)
    except Exception:
        # 崩了也不能让话题内容漏进调度台：像话题消息就 reject，否则退回旧行为 hub
        try:
            looks_like_topic_msg
        except NameError:
            looks_like_topic_msg = False
        out = {"action": "reject", "reaction": "🤷", "notice": "路由异常，请稍后重发"} \
            if looks_like_topic_msg else {"action": "hub", "reaction": None, "notice": None}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    main()
