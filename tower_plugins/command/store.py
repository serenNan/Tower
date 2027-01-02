"""store.py — 总指挥的聊天、排队指令和正在盯的回报，同存一份文件；刷新、关页、重启都不丢。"""
import contextlib
import fcntl
import json
import os
import time
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_app.plugin_api import Refused

ROOT = Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])
MSGS_MAX, QUEUE_MAX = 300, 60
LOG_MAX = 512 * 1024
SENDING_MAX = 120  # 「正在发」超过这么久：发的那个进程没了，送没送到说不准
THINK_MAX = 90


def folder():
    return Path(os.environ.get("TOWER_COMMAND_DIR") or ROOT / ".local/command")


def log(run, step, **fields):
    """一行一步；不写聊天、指令和回报的文字。"""
    path = folder() / "command.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX:
            path.replace(path.with_name(path.name + ".1"))
        with path.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{run}] {step} " + " ".join(f"{k}={v}" for k, v in fields.items()) + "\n")
    except OSError as exc:
        print(f"[command] 日志写不进去：{type(exc).__name__}", flush=True)


def load():
    """{seq, msgs, queue, watch}。读不出来就报错，不当成空的，免得下一次保存把原来的盖掉。"""
    try:
        data = json.loads((folder() / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"seq": 0, "msgs": [], "queue": [], "watch": []}
    except (OSError, ValueError) as exc:
        raise Refused("总指挥的聊天记录读不出来，先停在这里，免得盖掉原来的") from exc
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("msgs", "queue", "watch")):
        raise Refused("总指挥的聊天记录格式不对，先停在这里，免得盖掉原来的")
    return data


@contextlib.contextmanager
def edit():
    """锁内读、改、写；中途抛错就不写。"""
    folder().mkdir(parents=True, exist_ok=True)
    with open(folder() / "state.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load()
        before = json.dumps(data, ensure_ascii=False)
        yield data
        del data["msgs"][:-MSGS_MAX]
        after = json.dumps(data, ensure_ascii=False)
        if after != before:
            safe_save.write(folder() / "state.json", after, sync=True)


def add(data, role, **fields):
    data["seq"] += 1
    msg = {"id": data["seq"], "at": int(time.time()), "role": role, **fields}
    data["msgs"].append(msg)
    return msg


def find(rows, key):
    return next((r for r in rows if r["id"] == key), None)


def mark(data, item, state):
    """派发清单上那一条跟着变。"""
    msg = find(data["msgs"], item["msg"])
    one = find(msg.get("plan") or [], item["id"]) if msg else None
    if one:
        one["state"] = state


def settle(data, now=None):
    """上一个进程没做完的收个尾：发到一半的算结果不明，想到一半的算没答上来。"""
    now = now or time.time()
    for item in data["queue"]:
        if item["state"] == "sending" and now - item["since"] > SENDING_MAX:
            item.update(state="unknown", why="发到一半中断了，送没送到说不准，请到原会话看一下")
            mark(data, item, "unknown")
    for msg in data["msgs"]:
        if msg.get("state") == "thinking" and now - msg["at"] > THINK_MAX:
            msg.update(state="failed", text="想到一半中断了，点「再试一次」。")
