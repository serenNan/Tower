"""mirror_activity.py — 会话在做什么：从 transcript 末尾读最近一步（claude tool_use / codex function_call），
翻成「正在执行命令：npm test」这类一行。纯函数，输入是 transcript 的行；文字过 mask。"""
import json

from tower_app.features.web.core.mirror_mask import mask

CUT = 80
CLAUDE = {"Bash": ("正在执行命令", ("command",)), "Read": ("正在读文件", ("file_path",)),
          "Edit": ("正在编辑", ("file_path",)), "Write": ("正在编辑", ("file_path",)),
          "MultiEdit": ("正在编辑", ("file_path",)), "NotebookEdit": ("正在编辑", ("notebook_path",)),
          "Grep": ("正在搜索", ("pattern", "path")), "Glob": ("正在搜索", ("pattern", "path"))}
PI = {"bash": ("正在执行命令", ("command",)), "read": ("正在读文件", ("path",)),
      "edit": ("正在编辑", ("path",)), "write": ("正在编辑", ("path",)),
      "codemode": ("正在调工具", ("code",))}
CODEX = {"shell": "正在执行命令", "exec_command": "正在执行命令", "local_shell": "正在执行命令", "apply_patch": "正在编辑"}
AGY = {
    "run_command": ("正在执行命令", ("CommandLine", "command_line", "command")),
    "read_file": ("正在读文件", ("Path", "path", "absolute_path", "TargetFile")),
    "view_file": ("正在读文件", ("Path", "path", "absolute_path", "TargetFile")),
    "edit_file": ("正在编辑", ("Path", "path", "absolute_path", "TargetFile")),
    "write_file": ("正在编辑", ("Path", "path", "absolute_path", "TargetFile")),
    "replace_file_content": ("正在编辑", ("TargetFile", "Path", "path", "absolute_path")),
    "multi_replace_file_content": ("正在编辑", ("TargetFile", "Path", "path", "absolute_path")),
    "grep_search": ("正在搜索", ("Query", "query", "SearchPath", "path")),
    "codebase_search": ("正在搜索", ("Query", "query", "SearchPath", "path")),
    "list_directory": ("正在搜索", ("DirectoryPath", "path")),
    "search_web": ("正在搜索", ("query",)),
    "call_mcp_tool": ("正在调工具", ("ToolName", "ServerName")),
    "invoke_subagent": ("正在派子任务", ("Role", "TypeName")),
}
THINK = {"k": "思考中…", "v": ""}


def _one_line(v):
    if isinstance(v, list):
        v = " ".join(str(x) for x in v)
    return mask(" ".join(str(v).split()))[:CUT] if v else ""


def _claude_tool(b):
    name, inp = b.get("name") or "", b.get("input") if isinstance(b.get("input"), dict) else {}
    k, keys = CLAUDE.get(name, (f"正在调用 {name}" if name else "正在执行", ()))
    return {"k": k, "v": next((_one_line(inp[x]) for x in keys if inp.get(x)), "")}


def _codex_call(pl):
    try:
        a = json.loads(pl.get("arguments") or "{}")
    except ValueError:
        a = {}
    name = pl.get("name") or ""
    v = (a.get("command") or a.get("cmd") or a.get("input") or "") if isinstance(a, dict) else ""
    return {"k": CODEX.get(name, f"正在调用 {name}" if name else "正在执行"), "v": _one_line(v)}


def _pi_call(m):
    """pi 的 assistant message -> 最后一个 toolCall 翻成一行；没有工具调用就是「思考中」。"""
    blocks = [b for b in m.get("content") or [] if isinstance(b, dict)]
    for b in reversed(blocks):
        if b.get("type") != "toolCall":
            continue
        name = b.get("name") or ""
        inp = b.get("arguments") if isinstance(b.get("arguments"), dict) else {}
        k, keys = PI.get(name, (f"正在调用 {name}" if name else "正在执行", ()))
        return {"k": k, "v": next((_one_line(inp[x]) for x in keys if inp.get(x)), "")}
    return THINK


def _agy_call(o):
    """agy 的 PLANNER_RESPONSE -> 最后一个 tool_call 翻成一行；没有工具调用就是「思考中」。"""
    raw = o.get("tool_calls")
    calls = [tc for tc in raw if isinstance(tc, dict)] if isinstance(raw, list) else []
    if not calls:
        return THINK
    tc = calls[-1]
    name = str(tc.get("name") or "")
    inp = tc.get("args") if isinstance(tc.get("args"), dict) else {}
    k, keys = AGY.get(name, (f"正在调用 {name}" if name else "正在执行", ()))
    return {"k": k, "v": next((_one_line(inp[x]) for x in keys if inp.get(x)), "")}


def last_step(lines):
    """transcript 行（旧->新）-> {"k","v"}；末条是 tool_use / function_call 就是工具，否则「思考中」；读不出返回 None。"""
    for ln in reversed(lines):
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        if o.get("source") in ("MODEL", "USER_EXPLICIT") and o.get("type") in ("PLANNER_RESPONSE", "GENERIC", "USER_INPUT"):  # agy
            if o.get("source") == "MODEL" and o.get("type") == "PLANNER_RESPONSE":
                return _agy_call(o)
            return THINK
        if o.get("type") == "message" and isinstance(o.get("message"), dict):  # pi
            m = o["message"]
            if m.get("role") == "assistant":
                return _pi_call(m)
            if m.get("role") == "toolResult":
                return THINK
            continue
        if o.get("type") == "response_item" and isinstance(o.get("payload"), dict):  # codex
            pl = o["payload"]
            if pl.get("type") in ("function_call", "custom_tool_call"):
                return _codex_call(pl)
            if pl.get("type") in ("function_call_output", "custom_tool_call_output", "message", "reasoning"):
                return THINK
            continue
        if o.get("type") in ("user", "assistant") and not o.get("isMeta"):
            c = (o.get("message") or {}).get("content")
            blocks = [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []
            if o["type"] == "assistant" and blocks and blocks[-1].get("type") == "tool_use":
                return _claude_tool(blocks[-1])
            return THINK
    return None
