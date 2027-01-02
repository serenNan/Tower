"""其他程序的钩子格式 <-> Claude 钩子格式。run(agent, argv, d, handle)：翻进来、交给 hook.handle、翻回去。

Codex：格式与 Claude 基本一致；改文件走 apply_patch（补丁文本里逐个取出文件路径按 Write 校验）；MCP 名同 mcp__*。
Antigravity（agy）：PreInvocation（每次调模型前，带 lastUserInput）当作发消息，同一条消息只处理一次；PreToolUse 的
  toolCall.name/args 翻成 Claude 工具名；改写命令用 overwrite，并强制 BypassSandbox=false。
Codex 的命令改写还没在真机上验证生效：访客轮里 Codex 的命令一律拒绝（文件读写照常按项目目录放行），验证后再打开 CODEX_REWRITE。
守卫出错时偏严：访客轮里一律拒绝（agy、Codex 的钩子出错默认放行，所以这里自己兜底输出拒绝）。"""
import hashlib
import re

from . import state

_PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)
AGY_TOOLS = {"run_command": ("Bash", "CommandLine"), "read_file": ("Read", "Path"), "write_file": ("Write", "Path"),
             "edit_file": ("Edit", "Path"), "ask_question": ("AskUserQuestion", None), "manage_task": ("TodoWrite", None)}
CODEX_SAFE = {"update_plan": "TodoWrite"}
CODEX_REWRITE = False


def run(agent, argv, d, handle):
    fn = {"codex": _codex, "agy": _agy}.get(agent)
    if not fn:
        return handle(argv, d)
    try:
        return fn(argv, d, handle)
    except Exception as e:  # noqa: BLE001  翻译层自己出错：访客轮里拒绝/拦下，否则不干预
        return _fail(agent, argv, d, type(e).__name__)


def _sid(agent, d):
    return str((d.get("conversationId") if agent == "agy" else d.get("session_id")) or "")


def _fail(agent, argv, d, why):
    import os
    sid, sticky = _sid(agent, d), os.environ.get("TOWER_SHARE_GUARD_STICKY")
    try:
        armed = sticky or (state._SID.match(sid) and (state.state_dir() / f"{sid}.json").exists())
    except Exception:  # noqa: BLE001
        armed = True
    reason = f"沙箱分享：守卫出错已拒绝（{why}）"
    if argv[:1] == ["tool"] and armed:
        return {"decision": "deny", "reason": reason} if agent == "agy" else _deny(reason)
    text = str(d.get("lastUserInput") if agent == "agy" else d.get("prompt") or "")
    if argv[:1] == ["prompt"] and (sticky or "[外部访客·沙箱" in text):
        if agent == "agy":
            return {"injectSteps": [{"errorMessage": {"userMessage": reason}}], "terminationBehavior": "terminate"}
        return {"decision": "block", "reason": reason}
    return None


def _deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def _codex(argv, d, handle):
    if argv[:1] != ["tool"]:
        return handle(argv, d)
    tool, tin = str(d.get("tool_name", "")), d.get("tool_input")
    tin = tin if isinstance(tin, dict) else {}
    if tool in CODEX_SAFE:
        return handle(argv, {**d, "tool_name": CODEX_SAFE[tool]})
    if tool != "apply_patch":
        out = handle(argv, {**d, "tool_input": tin})
        o = (out or {}).get("hookSpecificOutput") or {}
        if o.get("updatedInput") and not CODEX_REWRITE:
            return _deny("沙箱分享：Codex 会话里访客这一轮暂不能运行命令（只能读写项目文件）")
        return out
    paths = [a or b for a, b in _PATCH_FILE.findall(str(tin.get("command", "")))]
    if not paths:
        return handle(argv, {**d, "tool_name": "apply_patch"})  # 认不出改哪些文件：访客轮里按未知工具拒绝
    for p in paths:
        out = handle(argv, {**d, "tool_name": "Write", "tool_input": {"file_path": p.strip()}})
        if out and out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
            return out
    return None


def _agy_common(d):
    return {"session_id": str(d.get("conversationId") or ""), "cwd": d.get("cwd") or ""}


def _agy(argv, d, handle):
    base = _agy_common(d)
    ev = argv[:1]
    if ev in (["start"], ["stop"]):
        return handle(ev, base)
    if ev == ["prompt"]:
        return _agy_prompt(base, str(d.get("lastUserInput") or ""), handle, busy=bool(d.get("invocationNum")))
    if ev != ["tool"]:
        return None
    call = d.get("toolCall") or {}
    name, field = AGY_TOOLS.get(call.get("name", ""), (call.get("name", ""), None))
    args = dict(call.get("args") or {})
    tin = {"command": args.get(field, "")} if name == "Bash" else ({"file_path": args.get(field, "")} if field else args)
    out = handle(ev, {**base, "tool_name": name, "tool_input": tin})
    o = (out or {}).get("hookSpecificOutput") or {}
    if o.get("permissionDecision") == "deny":
        return {"decision": "deny", "reason": o.get("permissionDecisionReason") or "沙箱分享：已拒绝"}
    if o.get("updatedInput"):
        if name != "Bash":
            return {"decision": "deny", "reason": "沙箱分享：无法改写这个工具，已拒绝"}
        return {"decision": "allow", "overwrite": {"CommandLine": o["updatedInput"]["command"], "BypassSandbox": False}}
    return None


def _agy_prompt(base, text, handle, busy=False):
    """PreInvocation 每次调模型都来，同一条用户消息只处理一次（按内容摘要记在状态目录）；
    busy：这一轮已经调过模型（主人中途插话），恢复权限要等本轮结束。"""
    sid = base["session_id"]
    if not state._SID.match(sid):
        return None
    mark = state.state_dir() / "agy-last" / sid
    digest = hashlib.sha256(text.encode()).hexdigest()
    try:
        if mark.read_text() == digest:
            return None
    except OSError:
        pass
    out = handle(["prompt"], {**base, "prompt": text, "busy": busy})
    if (out or {}).get("decision") == "block":  # 拦下的消息不记摘要：没停住的话下次还拦
        return {"injectSteps": [{"errorMessage": {"userMessage": out.get("reason", "")}}], "terminationBehavior": "terminate"}
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(digest)
    if not out:
        return None
    add = (out.get("hookSpecificOutput") or {}).get("additionalContext")
    return {"injectSteps": [{"systemMessage": {"systemMessage": add}}]} if add else None
