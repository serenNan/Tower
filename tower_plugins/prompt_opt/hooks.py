"""hooks.py — 指令润色插件对核心与其他插件暴露的钩子（对应 plugin.json 的 provides）。"""
from tower_plugins.prompt_opt import ui

MAX_DRAFT_CHARS = 6000


def chat_css():
    return ui.CSS


def chat_js():
    return ui.JS


def optimize(pane_id, draft, effort="", timeout_s=None, allow_cli_fallback=False, voice=True):
    """跨插件复用入口（现在只有语音转发在用，所以默认按听写纠错；打字的传 voice=False）：按目标会话加载三层文档与项目背景并润色 -> dict 或 None（超时/失败返回 None，不标红插件故障）。"""
    from tower_plugins.prompt_opt import context, heard, llm, rules

    text = str(draft or "").strip()
    if len(text) < 2 or len(text) > MAX_DRAFT_CHARS or text.startswith(("/", "!")):
        return None
    raw_effort = str(effort or "").strip().lower()
    use_effort = raw_effort if raw_effort in llm.VALID_EFFORTS else ""
    ctx = context.collect(pane_id)
    meta = ctx.get("meta") or {}
    rules_text, rule_sources = rules.load(meta)
    sources = list(rule_sources) + [s for s in (ctx.get("sources") or []) if s not in rule_sources]
    if voice and (extra := heard.section(text, ctx.get("context_text"), meta.get("sessions") or ())):
        rules_text = f"{rules_text}\n\n{extra}"
        sources.append("语音纠错")
    try:
        polished, model, used_effort = llm.optimize(
            text,
            rules_text=rules_text,
            context_text=ctx.get("context_text") or "",
            pane=meta.get("pane") or "",
            agent=meta.get("agent") or "",
            effort=use_effort,
            sources_count=len(sources),
            timeout_s=timeout_s,
            allow_cli_fallback=allow_cli_fallback,
        )
    except RuntimeError:
        return None
    if voice and heard.swapped(text, polished, meta.get("sessions") or ()):
        llm._log("-", "voice_swapped", f"pane={meta.get('pane') or ''} draft_len={len(text)} out_len={len(polished)}")
        return None
    return {
        "ok": True,
        "prompt": polished,
        "model": model,
        "effort": used_effort,
        "sources": sources,
    }
