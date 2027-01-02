"""todo_writer_mode.py — 实时进度面板由谁来写：self（干活的会话自己调 todo_write，默认）或 ds（后台 DeepSeek）。
hook、MCP、nudge 共用这一个判定入口；只依赖 local_config（env > .local/tower.env），保持轻量（hook 每轮都会 import）。
按会话覆盖：名单文件 <tower.env 同目录>/todo-ds-sessions.txt（每行一个会话 id，# 开头注释）或环境变量 TOWER_TODO_DS_SESSIONS（逗号分隔）。
默认值读法每次调用时才读，不在 import 时算。"""
import os

from tower_app import local_config

DEFAULT_MODEL = "auto/deepseek-v4.1-flash"        # 自动选号：国内、国际哪组还登着走哪组
DEFAULT_URL = "http://127.0.0.1:3425/v1/chat/completions"
SESSIONS_FILE = "todo-ds-sessions.txt"


def _listed():
    names = {x.strip() for x in os.environ.get("TOWER_TODO_DS_SESSIONS", "").split(",") if x.strip()}
    try:
        text = (local_config.env_file().parent / SESSIONS_FILE).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return names
    return names | {ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")}


def writer_of(session_id=None):
    """-> "ds" | "self"。名单里的会话强制 ds；否则看全局 TOWER_TODO_WRITER，认不出的值一律 self。"""
    if session_id and session_id in _listed():
        return "ds"
    return "ds" if local_config.get("TOWER_TODO_WRITER", "self").strip().lower() == "ds" else "self"


def ds_model():
    from tower_app.features.web.core import small_model
    return small_model.load()["model"] or DEFAULT_MODEL


def ds_url():
    from tower_app.features.web.core import small_model
    return small_model.load()["url"] or DEFAULT_URL
