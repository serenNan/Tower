"""OpenCode 的接入口：核心经 sessions/ai.py 来问，这里登记它会什么。没写的能力核心按「不支持」处理。"""
import math
import os
import sqlite3
from contextlib import closing

import tower_app.features.web.chat.mirror_status_line as status_line
from tower_app.features.web.core import fail_log
from tower_plugins.ai_opencode import records
from tower_plugins.ai_opencode.asking import answered, ask_screen, asking, question, shows  # noqa: F401 提问
from tower_plugins.ai_opencode.launch import launch  # noqa: F401 新建会话
from tower_plugins.ai_opencode.line import opencode_status as line  # noqa: F401 终端状态行
from tower_plugins.ai_opencode.proofs import read as started  # noqa: F401 派出过哪些会话
from tower_plugins.ai_opencode.records import card, messages, source, stamp  # noqa: F401 记录

PROGRAM, GUIDE, LOGIN = "opencode", "https://opencode.ai", "opencode auth login"
NO_STOP = "OpenCode 暂不支持网页停止，请在终端操作"
REVIEW_KEY = "Enter"  # 实测：多题确认页按 Enter 提交
SEND_NOW_KEY = ("enter",)
FIRST_MESSAGE = True  # 没有首条消息建不了会话
MODEL_NOTE = "DeepSeek · high"  # 新建会话时写给用户看的


def slash(pane):
    return {"items": [], "danger": []}


def board():
    """它自己的钩子在一轮结束时调用，把最后一段回答和花费记到看板。"""
    from tower_plugins.ai_opencode import board as entry  # 钩子专用，平时不加载
    entry.from_opencode()


def cwd(path):
    """会话所在目录：只读数据库里该 session 自己的 directory；查不到返回 None，不兜底。"""
    sid = records._sid(path)
    if not sid:
        return None
    try:
        db = (records._root("data") / "opencode.db").resolve()
        if not db.is_file():
            return None  # 只读解析绝不创建空库
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.5)) as c:
            c.execute("PRAGMA query_only=ON")
            row = c.execute("SELECT directory FROM session WHERE id=?", (sid,)).fetchone()
    except (OSError, sqlite3.Error, ValueError):
        fail_log.note()
        return None
    value = row[0] if row else None
    return value if isinstance(value, str) and os.path.isabs(value) and "\0" not in value else None


def status(meta):
    """OpenCode 没有可解析的终端额度 footer，改读本机 Magpie 额度缓存（同额度页口径，全账号合计）。
    模型/思考仍只认会话记录；取不到一律未知，不拿历史值或过期值填，渲染路径不做网络抓取。"""
    out = dict(status_line.UNKNOWN, runtime="opencode")
    try:
        sid = meta.get("sid")
        path = records.source(meta) if sid else None
        card = records.card(meta, path) if path else None
        if isinstance(card, dict) and card.get("model"):
            out["model"] = card["model"]
    except Exception:
        fail_log.note()
    try:
        from tower_app.features.web.core import mirror_plugins as plugins
        wb = plugins.ask("quota.workbuddy", default=None, safe=True) or {}
        remaining, total = wb.get("remaining"), wb.get("total")
        # available 不为 True（过期/未知/上次失败）就不显示，避免把旧数当当前值。
        if wb.get("available") is True and (isinstance(remaining, (int, float)) and isinstance(total, (int, float))
                                            and not isinstance(remaining, bool) and not isinstance(total, bool)
                                            and math.isfinite(remaining) and math.isfinite(total) and total > 0):
            out["credits"] = {"remaining": remaining, "total": total}
    except Exception:
        fail_log.note()
    return out


def login():
    from tower_app.features.sessions import ai_state
    return ai_state.has_json(records._root("data") / "auth.json") or None  # 也能靠环境变量或免费模型用，没有不等于用不了
