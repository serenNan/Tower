"""消息 MCP 的镜像桥：stdin/stdout JSON；不导入 tower_app。"""
import os
import sys
_REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))
for _p in (_REPO, os.path.join(_REPO, "skills", "central-hub", "scripts")):
    if _p not in sys.path:
        sys.path.append(_p)
from tower_app.features.web.core import fail_log  # noqa: E402
import contextlib
import json

import tower_app.features.web.chat.mirror_sessions as mirror_sessions


RUNTIMES = {"claude", "codex", "opencode", "pi", "agy"}
MAX_INPUT = 16384


def snapshot():
    """现查一份窗口身份；未知 runtime 不猜成 Claude。只认身份，不走整张会话列表：那要扫所有聊天记录。"""
    return rows(mirror_sessions.identities())


def rows(groups):
    """会话名单 -> 收件人名单；手上已有名单的（网页里）直接用它，别再现查一遍。发现失败的 None 原样带出。"""
    if groups is None:
        return None
    return [{"session_id": pane["sid"], "name": pane["name"],
             "runtime": pane["agent"], "pane": pane["id"],
             "status": pane.get("status", "unknown"),
             **{key: pane.get(key) for key in ("terminal_id", "workspace_id", "tab_id")}}
            for _, panes in groups for pane in panes
            if pane.get("agent") in RUNTIMES and pane.get("id")]


def deliver(recipient, text):
    if (not isinstance(recipient, dict) or not all(
            isinstance(recipient.get(key), str) and recipient[key]
            for key in ("session_id", "runtime", "pane"))
            or recipient["runtime"] not in RUNTIMES):
        return {"status": "failed", "detail": "收件身份不完整"}
    if (not isinstance(text, str) or not text.strip() or len(text) > 4000
            or text.lstrip().startswith(("!", "/"))):
        return {"status": "failed", "detail": "投递文本为空、过长或以命令前缀开头"}
    peers = snapshot()
    if peers is None:
        return {"status": "queued", "detail": "会话发现暂不可用，消息保留在收件箱"}
    matches = [peer for peer in peers if peer["session_id"] == recipient["session_id"]]
    pane_owner = [peer for peer in peers if peer["pane"] == recipient["pane"]]
    if not matches and not pane_owner:
        return {"status": "queued", "detail": "收件会话离线，消息保留在收件箱"}
    if (len(matches) != 1 or matches[0]["pane"] != recipient["pane"]
            or matches[0]["runtime"] != recipient["runtime"]
            or len(pane_owner) != 1 or pane_owner[0]["session_id"] != recipient["session_id"]):
        return {"status": "failed", "detail": "会话与 pane 归属已变化，未投递"}
    code, detail = mirror_sessions.send(recipient["pane"], text)
    # 502 也可能是写入后丢响应，不能当作确定未提交。
    status = {202: "submitted", 502: "unknown", 504: "unknown", 404: "queued"}.get(code, "failed")
    return {"status": status, "detail": ("已投递终端·待确认（非TUI提交回执）" if code == 202 else detail)}


def main(argv=None, *, stdin=None, stdout=None):
    argv = sys.argv[1:] if argv is None else argv
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    try:
        if argv == ["snapshot"]:
            payload = None
        elif argv == ["send"]:
            raw = stdin.read(MAX_INPUT + 1)
            if len(raw) > MAX_INPUT:
                raise ValueError("消息参数超过大小限制")
            payload = json.loads(raw)
            if (not isinstance(payload, dict) or set(payload) != {"recipient", "text"}
                    or not isinstance(payload["recipient"], dict)):
                raise ValueError("消息参数格式不正确")
        else:
            raise ValueError("仅支持 snapshot 或 send")
    except (ValueError, TypeError) as exc:
        result = {"status": "failed", "detail": str(exc)[:200]}
        print(json.dumps(result, ensure_ascii=False), file=stdout)
        return 1
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = snapshot() if payload is None else deliver(payload["recipient"], payload["text"])
    except Exception:
        # 发现/提交期间的异常（含 deliver 内的 ValueError/TypeError）不能安全证明消息未提交。
        fail_log.note()
        result = None if argv == ["snapshot"] else {
            "status": "unknown", "detail": "投递桥异常，可能已提交；禁止自动重发"}
    print(json.dumps(result, ensure_ascii=False), file=stdout)
    return 0


if __name__ == "__main__":
    fail_log.watch()
    raise SystemExit(main())
