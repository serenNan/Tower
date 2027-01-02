"""web.py — 旁聊插件 HTTP 路由：POST /sidechat/ask（带只读上下文调用快模型）。"""
import json

from tower_plugins.sidechat import context, llm

JSON = "application/json"
BODY_MAX = 65536


def _json_reply(handler, code, payload):
    return handler.reply(code, json.dumps(payload, ensure_ascii=False), JSON)


def post_ask(handler, path, _data):
    body = handler._json(BODY_MAX)
    if not isinstance(body, dict):
        return _json_reply(handler, 400, {"ok": False, "error": "请求格式不正确"})
    question = str(body.get("question") or "").strip()
    if not question:
        return _json_reply(handler, 400, {"ok": False, "error": "请先输入要追问的内容"})
    if len(question) > 4000:
        return _json_reply(handler, 400, {"ok": False, "error": "问题过长，请精简后再问"})
    pane = str(body.get("pane") or "").strip()
    raw_cites = body.get("cites") if isinstance(body.get("cites"), list) else []
    cites = [str(c).strip()[:1500] for c in raw_cites[:6] if str(c).strip()]
    raw_hist = body.get("history") if isinstance(body.get("history"), list) else []
    history = [
        {"role": "assistant" if h.get("role") == "assistant" else "user", "text": str(h.get("text") or "").strip()[:2000]}
        for h in raw_hist[-10:]
        if isinstance(h, dict) and str(h.get("text") or "").strip()
    ]
    ctx_text = context.snapshot(pane)
    try:
        answer, model = llm.ask(question, ctx_text, cites, history, pane=pane)
    except RuntimeError as exc:
        return _json_reply(handler, 502, {"ok": False, "error": str(exc)})
    return _json_reply(handler, 200, {"ok": True, "answer": answer, "model": model, "used_context": bool(ctx_text)})
