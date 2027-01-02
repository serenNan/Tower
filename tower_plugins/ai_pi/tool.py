"""Pi 的接入口：核心经 sessions/ai.py 来问，这里登记它会什么。没写的能力核心按「不支持」处理。"""
import glob
import os

from tower_app.features.web.chat.mirror_draft import input_text  # noqa: F401 输入框也是 ❯ 加上下横线，跟 Claude Code 一样
from tower_plugins.ai_pi import waitline as QUEUE  # noqa: F401 取回排队消息
from tower_plugins.ai_pi import records
from tower_plugins.ai_pi.records import card  # noqa: F401 上下文用量

LIKE_CLAUDE = True  # 确认框和指令跟 Claude Code 一样，用核心现成的读法
STEADY = True  # 记录文件建好就不挪
WAIT_ATTACH = True
CLEAR_UNSENT = True
PROGRAM, GUIDE, LOGIN = "pi", "https://pi.dev", "pi"
SEND_NOW_KEY = ("enter",)
TITLE = "DeepSeek（Pi）"
MODEL_NOTE = "DeepSeek V4.1 Flash · high"
MODEL, THINKING = "wb-local/auto/deepseek-v4.1-flash", "high"


def find(sid):
    """会话编号（只含字母数字和横线）-> 记录文件。"""
    base = os.environ.get("TOWER_PI_SESSIONS") or os.path.expanduser("~/.pi/agent/sessions")
    return next(iter(glob.glob(f"{base}/*/*_{sid}.jsonl")), None)


def start_args():
    return ["--model", MODEL, "--thinking", THINKING]


def slash(pane):
    from tower_app.features.web.chat import mirror_slash
    return {"items": mirror_slash.items(pane.get("cwd")), "danger": list(mirror_slash.DANGER)}


def fill(st, pane, path):
    """状态行：模型、档位取会话记录最后一条回复；额度是本机 WorkBuddy 池，可用才显示「积分」。"""
    info = records.latest(path) if path else None
    if not info:
        return st
    out = dict(st)
    if not out.get("model") and info.get("model"):
        out["model"] = info["model"]
    if info.get("effort"):
        out["effort"] = info["effort"]
    credits = records.credits()
    if credits and not out.get("credits"):
        out["credits"] = credits
    if out.get("source") == "unknown" and any(out.get(k) for k in ("model", "effort", "credits")):
        out["source"] = "record"
    return out


def rewind_open(pane):
    from tower_plugins.ai_pi import rewind
    return rewind.open_menu(pane)


def rewind_pick(pane, key):
    from tower_plugins.ai_pi import rewind
    return rewind.pick(pane, key)


def rewind_cancel(pane):
    from tower_plugins.ai_pi import rewind
    return rewind.cancel(pane)


def board():
    """它自己的扩展在一轮结束时调用，把最后一段回答记到看板。"""
    from tower_plugins.ai_pi import board as entry
    entry.from_pi()


def login():
    from tower_app.features.sessions import ai_state
    home = os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent"
    return ai_state.has_json(f"{home}/auth.json") or ai_state.has_json(f"{home}/models.json", "providers") or None  # 自己配了接口也算；还能靠环境变量
