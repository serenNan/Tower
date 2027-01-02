"""Codex（CLI + 桌面端）的接入口：核心经 sessions/ai.py 来问，这里登记它会什么。没写的能力核心按「不支持」处理。"""
import json
import os

from tower_app import local_config
from tower_plugins.ai_codex import args as codex_args
from tower_plugins.ai_codex import records
from tower_plugins.ai_codex import switch as SWITCH  # noqa: F401 切模型和档位
from tower_plugins.ai_codex.bar import status as status_bar  # noqa: F401
from tower_plugins.ai_codex.model import model as model_name  # noqa: F401
from tower_plugins.ai_codex.records import backing_file, chain, locate, mine, root, title_sid  # noqa: F401
from tower_plugins.ai_codex.switch import disabled_composer as composer_disabled, input_text  # noqa: F401

PROGRAM, GUIDE, LOGIN = "codex", "https://github.com/openai/codex", "codex login"
TITLE = "Codex"
ORDER = 10
MODEL_NOTE = ""
DEFAULT_MODEL = "gpt-6.1-sol"
DEFAULT_EFFORT = "medium"
NO_5H = True
BG_FOREGROUND = True
SEND_NOW_KEY = ("up", "enter")
VIRTUAL_PREFIX = "codex-canonical:"


def start_args():
    return ["-m", DEFAULT_MODEL, "-c", f"model_reasoning_effort={DEFAULT_EFFORT}"]


def with_profile(args):
    """本机配了默认走哪个 profile（如号池）就带上；没配、或参数里已经指定了，原样返回。"""
    name = local_config.get("TOWER_CODEX_PROFILE")
    return ["-p", name, *args] if name and "-p" not in args else list(args)


def model_args(model, effort):
    return codex_args.launch_args(model, effort)


def resume_args(session, model, effort):
    return ["resume", session, *(["-m", model] if model else []),
            *(["-c", f"model_reasoning_effort={effort}"] if effort else [])]


def source(pane):
    from tower_plugins.ai_codex import history
    return history.source(pane)


def messages(path, limit=80):
    from tower_plugins.ai_codex import history
    return history.messages(path, limit)


def stamp(path):
    from tower_plugins.ai_codex import history
    return history.stamp(path)


def fill(st, pane, path):
    from tower_plugins.ai_codex import status
    return status.fill(st, pane, path)


def started(path, names):
    from tower_plugins.ai_codex import proofs
    return proofs.read(path, names, 16 * 1024 * 1024)


def merge_sessions(panes, groups):
    from tower_plugins.ai_codex import desktop
    return desktop.merge(panes, groups)


def desktop_post(handler, pane, action):
    from tower_plugins.ai_codex import routes
    return routes.post(handler, pane, action)


def desktop_send(pane, text, files=()):
    from tower_plugins.ai_codex import input as codex_input
    return codex_input.send(pane, text, files) if files else codex_input.send(pane, text)


def desktop_stop(pane):
    from tower_plugins.ai_codex import input as codex_input
    return codex_input.stop(pane)


def desktop_approval(pane):
    from tower_plugins.ai_codex import owned
    return owned.snapshot(pane)


def desktop_input(pane, kind):
    from tower_plugins.ai_codex import features
    return (features.skills if kind == "slash" else features.mode)(pane)


def wait_stamp():
    from tower_plugins.ai_codex import owned
    return owned.stamp()


def form_attrs(pane):
    from tower_plugins.ai_codex import ui
    return ui.form_attrs(pane)


def desktop_menu():
    from tower_plugins.ai_codex import ui
    return ui.menu_items()


def _codex_item(i, turn):
    text = turn.get("label") or turn.get("text") or turn.get("id") or f"轮次 {i}"
    return {"i": i, "id": turn.get("id") or f"t{i}", "text": str(text), "sel": False, "cur": False}


def rewind_open(pane):
    if pane.get("source") == "desktop":
        from tower_plugins.ai_codex import features
        code, body = features.history(pane)
        if code != 200:
            return code, body
        data = json.loads(body) if isinstance(body, str) else body
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            return 409, "没读到 Codex 的轮次记录"
        return 200, json.dumps({"level": "list", "items": [_codex_item(i, x) for i, x in enumerate(items)],
                                "up": False, "down": False})
    from tower_plugins.ai_codex import rewind
    return rewind.open_menu(pane)


def rewind_pick(pane, key):
    if pane.get("source") == "desktop":
        from tower_plugins.ai_codex import features
        if not isinstance(key, str) or not key:
            return 400, "bad request"
        code, body = features.revert(pane, key)
        if code != 202:
            return code, body
        if isinstance(body, dict):
            return 200, json.dumps(dict(body, done=True))
        return 200, json.dumps({"done": True, "id": key, "label": "Restore conversation"})
    from tower_plugins.ai_codex import rewind
    return rewind.pick(pane, key)


def rewind_cancel(pane):
    if pane.get("source") == "desktop":
        return 200, json.dumps({"ok": True})
    from tower_plugins.ai_codex import rewind
    return rewind.cancel(pane)


def rewind_edit(pane, message, current):
    from tower_plugins.ai_codex import rewind_identity
    return rewind_identity.restore(pane, message, current)


def candidates(base):
    from tower_plugins.ai_codex import lineage
    return lineage.candidates(base)


def prepare_plan(pane):
    from tower_plugins.ai_codex import hooks_review
    return hooks_review.plan_cmds(pane)


def prepare_pane(pane, step, run_fn, sleep_fn, log_fn, tries=3):
    from tower_plugins.ai_codex import hooks_review
    return hooks_review.trust_hooks(pane, step, run_fn, sleep_fn, log_fn, tries=tries)


def done_watch():
    from tower_plugins.ai_codex import done_watch as mod
    return mod.main()


def close_idle(argv=None):
    from tower_plugins.ai_codex import close_idle as mod
    return mod.main(argv)


def login():
    from tower_app.features.sessions import ai_state
    code, said = ai_state.run(PROGRAM, "login", "status")
    if code == 0:
        return True
    if "not logged in" not in said.lower():
        return None  # 命令自己出了错，不等于没登录
    try:
        import tomllib
        with open(os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "config.toml"), "rb") as file:
            conf = tomllib.load(file)
    except OSError:
        return False
    except ValueError:
        return None
    return None if conf.get("model_provider") or conf.get("profile") else False  # 走自己配的接口，不用官方登录
