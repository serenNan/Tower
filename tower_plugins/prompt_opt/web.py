"""web.py — 指令润色插件 HTTP 路由：POST /prompt-opt/run（三层文档 + 实时项目背景只读润色，支持手动与自动防抖快超时）。"""
import json
import re

from tower_plugins.prompt_opt import context, handoff, llm, rules

JSON = "application/json"
TRACE = re.compile(r"(?:want|fire)_(?:enter|empty|change)|queued|drop_typed|drop_edit|expired|left_queued|flush|flush_refused|ime_enter_skip")
PANE = re.compile(r"[\w:.-]{1,40}")
BODY_MAX = 1_500_000
HANDOFF_MAX = 131_072
MAX_DRAFT_CHARS = 6000
AUTO_TIMEOUT_S = 8
AUTO_VISION_TIMEOUT_S = 12


def _json_reply(handler, code, payload):
    return handler.reply(code, json.dumps(payload, ensure_ascii=False), JSON)


def post_run(handler, path, _data):
    body = handler._json(BODY_MAX)
    if not isinstance(body, dict):
        return _json_reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    draft = str(body.get("draft") or "").strip()
    if len(draft) < 2:
        return _json_reply(handler, 400, {"ok": False, "error": "请先输入至少 2 个字的草稿"})
    if len(draft) > MAX_DRAFT_CHARS:
        return _json_reply(handler, 400, {"ok": False, "error": "草稿过长，请分段后再润色"})
    if draft.startswith("/"):
        return _json_reply(handler, 400, {"ok": False, "error": "斜杠指令无需润色"})
    if draft.startswith("!"):
        return _json_reply(handler, 400, {"ok": False, "error": "终端命令无需润色"})

    pane = str(body.get("pane") or "").strip()
    raw_effort = str(body.get("effort") or "").strip().lower()
    effort = raw_effort if raw_effort in llm.VALID_EFFORTS else ""
    is_auto = bool(body.get("auto"))
    attachments = llm.sanitize_attachments(body.get("attachments"))

    ctx = context.collect(pane)
    meta = ctx.get("meta") or {}
    rules_text, rule_sources = rules.load(meta)
    sources = list(rule_sources) + [s for s in (ctx.get("sources") or []) if s not in rule_sources]
    att_label = llm.attachment_source_label(attachments)
    if att_label:
        sources.insert(0, att_label)
    has_img = any(a.get("data_url") for a in attachments)
    timeout_s = (AUTO_VISION_TIMEOUT_S if has_img else AUTO_TIMEOUT_S) if is_auto else None

    try:
        polished, model, used_effort = llm.optimize(
            draft,
            rules_text=rules_text,
            context_text=ctx.get("context_text") or "",
            pane=meta.get("pane") or "",
            agent=meta.get("agent") or "",
            effort=effort,
            sources_count=len(sources),
            timeout_s=timeout_s,
            allow_cli_fallback=not is_auto,
            attachments=attachments,
        )
    except RuntimeError as exc:
        return _json_reply(handler, 502, {"ok": False, "error": str(exc)})

    return _json_reply(
        handler,
        200,
        {
            "ok": True,
            "prompt": polished,
            "model": model,
            "effort": used_effort,
            "sources": sources,
        },
    )


def post_trace(handler, path, _data):
    """页面按下发送后走到了哪一步；只收认得的步骤名、会话和字数。"""
    body = handler._json(256)
    ok = isinstance(body, dict) and all(isinstance(body.get(k), str) for k in ("ev", "pane")) and type(body.get("n")) is int
    if not ok or not TRACE.fullmatch(body["ev"]) or not PANE.fullmatch(body["pane"]):
        return _json_reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    llm._log("page", body["ev"], f"pane={body['pane']} len={min(max(body['n'], 0), 99999)}")
    return _json_reply(handler, 200, {"ok": True})


def post_handoff(handler, path, _data):
    """页面被整个换掉时接手那条已点发送的草稿；立刻回，润色和投递在后台做。"""
    job = handoff.parse(handler._json(HANDOFF_MAX))
    if job is None:
        return _json_reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    handoff.start(job)
    return _json_reply(handler, 202, {"ok": True})


def post_handoff_state(handler, path, _data):
    body = handler._json(256)
    if not isinstance(body, dict) or not isinstance(body.get("id"), str) or not handoff._ID.fullmatch(body["id"]):
        return _json_reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    return _json_reply(handler, 200, {"ok": True, "state": handoff.state(body["id"], body.get("giveup") is True)})
