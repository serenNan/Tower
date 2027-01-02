"""原生 ServerRequest 到现有审批卡片的窄映射，不推测历史请求 ID。"""
import json
import secrets

from tower_app.features.web.core.mirror_mask import display

DECISIONS = {"accept": "允许一次", "decline": "拒绝", "cancel": "停止本轮"}
METHODS = {"item/commandExecution/requestApproval", "item/fileChange/requestApproval", "item/tool/requestUserInput"}


def prepare(event, sid, turn):
    if len(json.dumps(event).encode()) > 128 * 1024:
        raise ValueError("审批内容过大，请在 Codex 中处理")
    params, rid = event.get("params"), event.get("id")
    if (event.get("method") not in METHODS or not isinstance(params, dict) or
            params.get("threadId") != sid or params.get("turnId") != turn or
            isinstance(rid, bool) or not isinstance(rid, (str, int)) or len(str(rid)) > 256):
        raise ValueError("此请求不是当前轮的可交互审批")
    token = secrets.token_urlsafe(24)
    pending = dict(request_id=rid, token=token, params=params, method=event["method"])
    if event["method"] == "item/tool/requestUserInput":
        card = _questions(params)
    else:
        available = params.get("availableDecisions")
        allowed = [d for d in (available if isinstance(available, list) else ("accept", "decline", "cancel"))
                   if isinstance(d, str) and d in DECISIONS]
        if not allowed:
            raise ValueError("此审批需要原客户端的专用授权")
        pending["decisions"] = allowed
        cmd = params.get("command") or ""
        details = _details(event["method"], params)
        card = dict(q=details,
                    opts=[dict(n=i + 1, t=DECISIONS[d], no=d != "accept") for i, d in enumerate(allowed)])
        if cmd:
            card.update(tool="Bash", cmd=display(str(cmd)), ask=details)
    pending["card"] = dict(card, id=token, approval_token=token, source="codex")
    return pending


def _details(method, params):
    network = params.get("networkApprovalContext")
    title = ("允许这次文件修改？" if method == "item/fileChange/requestApproval" else
             "允许这次网络访问？" if isinstance(network, dict) else "允许运行这次命令？")
    lines = [title]
    if params.get("reason"):
        lines.append(str(params["reason"]))
    if isinstance(network, dict):
        lines += ["目标：" + str(network.get("host") or "未知"), "协议：" + str(network.get("protocol") or "未知")]
    if params.get("grantRoot"):
        lines.append("请求目录：" + str(params["grantRoot"]))
    if params.get("additionalPermissions"):
        lines.append("附加权限：" + json.dumps(params["additionalPermissions"], ensure_ascii=False))
    return display("\n".join(lines))


def _questions(params):
    questions = params.get("questions")
    if not isinstance(questions, list) or not 0 < len(questions) <= 8:
        raise ValueError("此问题需要在 Codex 中回答")
    rows, ids = [], set()
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("问题格式不可识别")
        key, options = question.get("id"), question.get("options")
        if (not isinstance(key, str) or key in ids or question.get("isSecret") or
                not isinstance(options, list) or not 0 < len(options) <= 30):
            raise ValueError("此问题需要在 Codex 中输入文字或秘密内容")
        ids.add(key)
        choices = [dict(n=i + 1, t=display(str(o["label"])), d=display(str(o.get("description") or "")))
                   for i, o in enumerate(options) if isinstance(o, dict) and isinstance(o.get("label"), str)]
        if len(choices) != len(options):
            raise ValueError("问题选项不可识别")
        rows.append(dict(q=display(str(question.get("question") or question.get("header") or key)), multi=False, opts=choices))
    return dict(q=rows[0]["q"], opts=rows[0]["opts"], qs=rows, multi=True)


def answer(pending, body):
    if pending["method"] != "item/tool/requestUserInput":
        if set(body) != {"approval_token", "n"} or type(body["n"]) is not int:
            raise ValueError("审批选择无效")
        n, choices = body["n"], pending["decisions"]
        if not 1 <= n <= len(choices):
            raise ValueError("审批选择无效")
        return dict(decision=choices[n - 1])
    questions = pending["params"]["questions"]
    selected = body.get("answers") if "answers" in body else [body.get("multi")]
    if (not set(body) <= {"approval_token", "answers", "multi", "q"} or
            not isinstance(selected, list) or len(selected) != len(questions)):
        raise ValueError("问题答案无效")
    out = {}
    for question, indices in zip(questions, selected):
        if (not isinstance(indices, list) or len(indices) != 1 or type(indices[0]) is not int or
                not 1 <= indices[0] <= len(question["options"])):
            raise ValueError("请选择一个已提供的选项")
        out[question["id"]] = dict(answers=[question["options"][indices[0] - 1]["label"]])
    return dict(answers=out)
