"""Claude Code 的接入口：核心经 sessions/ai.py 来问，这里登记它会什么。没写的能力核心按「不支持」处理。"""
import json

from tower_plugins.ai_claude.records import find, mine, root  # noqa: F401

PROGRAM, GUIDE, LOGIN = "claude", "https://claude.com/claude-code", "claude auth login"
TITLE = "Claude"
SHORT = "Claude"
ORDER = 1
MODEL_NOTE = ""
LIKE_CLAUDE = True
STEADY = True
KEYS = True
SEND_NOW_KEY = ("ctrl+enter",)
ASKS = True
FREE_TEXT_ASK = True
WAIT_ATTACH = True
CLEAR_UNSENT = True

_LAZY = ("SWITCH", "AGENTS", "input_text", "busy", "status_bar", "mode", "bg_state", "bg_footer", "bg_run", "receipt", "receipt_waiting", "QUEUE")


def __getattr__(name):
    """按需导入重模块，避免 Stop 钩子启动时把网页/模型/子代理全套导进来。"""
    if name == "SWITCH":
        from tower_plugins.ai_claude import switch
        return switch
    if name == "AGENTS":
        from tower_plugins.ai_claude import subagents
        return subagents
    if name in ("input_text", "busy"):
        from tower_app.features.web.chat import mirror_draft
        return getattr(mirror_draft, name)
    if name == "status_bar":
        from tower_plugins.ai_claude.bar import status
        return status
    if name == "mode":
        from tower_plugins.ai_claude.mode import mode
        return mode
    if name in ("bg_state", "bg_footer", "bg_run"):
        from tower_plugins.ai_claude import background
        return getattr(background, name[3:])
    if name == "receipt":
        from tower_plugins.ai_claude.receipts import receipt
        return receipt
    if name == "QUEUE":
        from tower_plugins.ai_claude import waitline
        return waitline
    if name == "receipt_waiting":
        from tower_plugins.ai_claude.receipts import waiting
        return waiting
    raise AttributeError(name)


def slash(pane):
    from tower_app.features.web.chat import mirror_slash
    return {"items": mirror_slash.items(pane.get("cwd")), "danger": list(mirror_slash.DANGER)}


def start_args():
    return ["--model", "opus"]


def model_args(model, effort):
    import tower_app.features.sessions.claude_models as claude_models
    model = claude_models.latest(model)
    parts = [("--model", model), ("--effort", effort)]
    return [x for flag, v in parts if v for x in (flag, v)]


def resume_args(session, model, effort):
    import tower_app.features.sessions.claude_models as claude_models
    model = claude_models.latest(model)
    return ["--resume", session, *(["--model", model] if model else []), *(["--effort", effort] if effort else [])]


def fill(st, pane, path):
    from tower_plugins.ai_claude import status
    return status.fill(st, pane, path)


def rewind_open(pane):
    from tower_plugins.ai_claude import rewind
    return rewind.open_menu(pane)


def rewind_pick(pane, text):
    from tower_plugins.ai_claude import rewind
    return rewind.pick(pane, text)


def rewind_act(pane, n):
    from tower_plugins.ai_claude import rewind
    return rewind.act(pane, n)


def rewind_cancel(pane):
    from tower_plugins.ai_claude import rewind
    return rewind.cancel(pane)


def board():
    from tower_plugins.ai_claude import board as entry
    entry.from_claude()


def login():
    """问它自己：钥匙串、令牌过期这些只有它知道。"""
    from tower_app.features.sessions import ai_state
    try:
        return json.loads(ai_state.run(PROGRAM, "auth", "status", "--json")[1])["loggedIn"]
    except (ValueError, KeyError, TypeError):
        return None
