"""额度插件给核心与其他插件提供的口子与后台任务启停。"""
import time

from tower_plugins.quota import (
    mirror_agy_quota,
    mirror_line_cost_ui,
    mirror_quota,
    mirror_session_usage,
    mirror_ui_quotacard,
    mirror_usage,
    tip,
    tip_ui,
)


def start():
    mirror_quota.start()
    tip.start()


def stop():
    tip.stop()
    mirror_quota.stop()


def chat_css():
    return mirror_ui_quotacard.CSS + tip_ui.CSS


def chat_js():
    return mirror_ui_quotacard.JS + tip_ui.JS


_models = {}  # 会话号 -> (时刻, 模型)：会话页一直在轮询，20 秒内不重复翻记录


def model_of(pane):
    """这个会话现在用的模型：只读会话记录，不读屏。"""
    at, model = _models.get(pane["sid"], (0, None))
    if not 0 <= time.time() - at < 20:
        model = _read_model(pane)
        if len(_models) > 200:
            _models.clear()
        _models[pane["sid"]] = (time.time(), model)
    return model


def _read_model(pane):
    from tower_app.features.web.chat import mirror_sessions, mirror_status_fill
    return mirror_status_fill.status_fast(pane, mirror_sessions.transcript_path(pane)).get("model")


def _own(pane):
    return bool(pane.get("sid")) and not pane.get("readonly") and pane.get("source") != "desktop"


def chat_feed(pane, part):
    return {"quota_tip": tip.safe_info(pane, model_of) if _own(pane) else None}


def chat_notice(pane, data, tok, guest):
    return tip_ui.bar(pane["id"]) if tok and not guest and _own(pane) else ""


def claude_quota(now=None):
    return mirror_usage.quota(now)


def agy_for_model(model, now=None):
    return mirror_agy_quota.for_model(model, now)


def workbuddy_quota():
    return mirror_quota.snapshot().get("workbuddy") or {}


def line_cost_annotate(groups, now=None):
    mirror_line_cost_ui.annotate(groups, now)


def line_cost_of(task_id, created, now=None):
    return mirror_line_cost_ui.of(task_id, created, now)


def line_cost_pieces(d, now=None):
    return mirror_line_cost_ui.pieces(d, now)


def note_live(groups):
    mirror_session_usage.note_live(groups)
