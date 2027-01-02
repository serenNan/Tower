"""桌面 Codex 的源专属 HTTP 动作，不转发 Claude 键盘控制。"""
import json
from urllib.parse import quote

import tower_app.features.web.chat.mirror_act as mirror_act
import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_plugins.ai_codex.files as files
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core.mirror_csp import TEXT


def _reply(handler, result):
    code, body = result
    return handler.reply(code, json.dumps(body) if isinstance(body, dict) else body,
                         "application/json" if isinstance(body, dict) else TEXT)


def _send(handler, pane):
    body = handler._json(16384)
    if not (isinstance(body, dict) and set(body) in ({"text"}, {"text", "files"}) and
            isinstance(body.get("text"), str) and isinstance(body.get("files", []), list)):
        return handler.reply(400, "bad request", TEXT)
    text, attached = body["text"].strip(), body.get("files", [])
    try:
        inputs = files.inputs(pane, text, attached) if attached else [{"type": "text", "text": text}]
    except ValueError as error:
        return handler.reply(400, str(error), TEXT)
    code, message, metadata = receipt.dispatch(sess, pane, text, handler.headers.get("X-Send-Id", ""),
                                               handler.headers.get("X-Send-Identity", ""), files=attached)
    visible = "\n".join(item["text"] for item in inputs if item["type"] == "text")
    extra = [("X-Raw", quote(sess.raw_key(visible)))] if code == 202 else []
    return handler.reply(code, message, TEXT, metadata + extra)


def post(handler, pane, action):
    if action == "send":
        return _send(handler, pane)
    if action == "send-dismiss":
        body = handler._json(256)
        if not (isinstance(body, dict) and list(body) == ["id"] and isinstance(body["id"], str)):
            return handler.reply(400, "bad request", TEXT)
        return _reply(handler, receipt.dismiss(pane, body["id"], handler.headers.get("X-Send-Identity", "")))
    if action == "upload":
        return _reply(handler, files.upload(handler.headers, handler.rfile, pane))
    if action == "stop":
        result = mirror_act.stop(pane) if handler._empty(64) else (400, "bad request")
        return _reply(handler, result)
    if action == "choose":
        import tower_plugins.ai_codex.owned as owned
        return _reply(handler, owned.choose(pane, handler._json(16384)))
    if action in ("mode", "rewind"):
        return _feature(handler, pane, action)
    return handler.reply(403, "Codex 不支持此终端操作，请使用已提供的原生操作", TEXT)


def _feature(handler, pane, action):
    import tower_plugins.ai_codex.features as features
    body = handler._json(1024)
    if action == "mode" and isinstance(body, dict) and set(body) == {"profile_id"}:
        return _reply(handler, features.set_mode(pane, body["profile_id"]))
    if action == "mode" and isinstance(body, dict) and set(body) == {"collaboration_mode"}:
        return _reply(handler, features.set_collaboration(pane, body["collaboration_mode"]))
    if action == "rewind" and body == {"op": "open"}:
        return _reply(handler, features.history(pane))
    if action == "rewind" and isinstance(body, dict) and set(body) == {"op", "id"} and body["op"] == "pick":
        # 前端按 {"done":true,...} 处理；成功要把 label/原文一起给前端（缺 label 就不剪裁、不回填）
        code, res = features.revert(pane, body["id"])
        if code != 202:
            return _reply(handler, (code, res))
        done = dict(res, done=True) if isinstance(res, dict) else {"done": True, "id": body["id"], "label": "Restore conversation"}
        return _reply(handler, (200, done))
    if action == "rewind" and body == {"op": "cancel"}:
        return _reply(handler, (200, {"closed": True}))
    if action == "rewind" and isinstance(body, dict) and set(body) == {"op", "before_turn_id"} and body["op"] == "revert":
        return _reply(handler, features.revert(pane, body["before_turn_id"]))
    return handler.reply(400, "bad request", TEXT)
