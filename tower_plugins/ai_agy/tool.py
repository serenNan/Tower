"""Antigravity CLI（agy）的接入口：核心经 sessions/ai.py 来问，这里登记它会什么。没写的能力核心按「不支持」处理。"""
from tower_plugins.ai_agy import waitline as QUEUE  # noqa: F401 取回排队消息
from tower_plugins.ai_agy import records
from tower_plugins.ai_agy import subagents as AGENTS  # noqa: F401 它派出的子代理
from tower_plugins.ai_agy import switch as SWITCH  # noqa: F401 切模型和档位
from tower_plugins.ai_agy.bar import mode, status as status_bar  # noqa: F401
from tower_plugins.ai_agy.receipts import receipt  # noqa: F401
from tower_plugins.ai_agy.records import card, find, pane_sid as live_sid, latest, new_session, workspace_cwd as cwd  # noqa: F401
from tower_plugins.ai_agy.records import launch_args as model_args, is_transcript as mine, record_pane  # noqa: F401
from tower_plugins.ai_agy.slash import slash  # noqa: F401
from tower_plugins.ai_agy.switch import busy, input_text  # noqa: F401

LIKE_CLAUDE = True  # 确认框、选项跟 Claude Code 一样，用核心现成的读法
KEYS = True
SEND_NOW_KEY = ("alt+m",)
ASKS = True
NO_SESSION_ID = True
PROGRAM, GUIDE, LOGIN = "agy", "https://antigravity.google", "agy"
TITLE = "Gemini（Agy）"
MODEL_NOTE = "Gemini 4 Neon · Medium"
MODEL = "gemini-4-neon-medium"
NOT_READY = "agy 在新目录首次启动通常停在目录信任确认，未发送首条消息；请到 Mac 的该 pane 手动确认信任后重新创建"


def root():
    return records.brain()


def sid(pane_id, reported=None):
    """会话号由 agy 自己生成：herdr 报了可信的就用，否则查台账和启动时记的对应表。"""
    return reported if records.valid(reported) else records.ledger_sid(pane_id)


def cwd_stamp(path):
    """目录不在会话记录里，记在另一个文件：那个文件变了也要重读。"""
    stamp = records.metadata_stamp()
    return stamp[1:] if stamp else None


def start_args():
    return records.launch_args(MODEL, "")


def resume_args(session, model, effort):
    return ["--conversation", session, *records.launch_args(model, effort)]


def fill(st, pane, path):
    from tower_plugins.ai_agy import status
    return status.fill(st, path)


def session_start():
    from tower_plugins.ai_agy import board as entry
    entry.session_start()


def board():
    from tower_plugins.ai_agy import board as entry
    entry.from_agy()


def login():
    """登录存在系统钥匙串，只问有没有这一条，不取内容；连不上钥匙串时它才写成文件。"""
    import os
    import sys
    from tower_app.features.sessions import ai_state
    if os.path.exists(os.path.join(os.path.dirname(records.brain()), "antigravity-oauth-token")):
        return True
    if sys.platform != "darwin":
        return None
    code = ai_state.run("security", "find-generic-password", "-s", "gemini", "-a", "antigravity")[0]
    return {0: True, 44: False}.get(code)
