"""顶层 type=message 的会话记录行（Pi 是这种）：认文件、取目录，把一行换成通用的内容块。只看行的形状，不问是哪个工具写的。"""
import json
import os
import re

_JS_NAME = re.compile(r"\btools\.([A-Za-z_][\w]*)")
TOOLS = {"bash": "Bash", "read": "Read", "edit": "Edit", "write": "Write", "grep": "Grep", "glob": "Glob"}
KEYS = {"path": "file_path", "filePath": "file_path", "oldText": "old_string", "newText": "new_string"}


def tool(b):
    """pi 的 toolCall -> claude 的 tool_use：小写工具名、path 与 edits[].oldText 参数名归到既有口径。"""
    name = str(b.get("name") or "")
    inp = dict(b["arguments"]) if isinstance(b.get("arguments"), dict) else {}
    if "path" in inp and "file_path" not in inp:
        inp["file_path"] = inp.pop("path")
    if isinstance(inp.get("edits"), list):
        inp["edits"] = [{KEYS.get(k, k): v for k, v in e.items()} if isinstance(e, dict) else e for e in inp["edits"]]
    return {"type": "tool_use", "id": b.get("id"), "name": TOOLS.get(name, name), "input": inp, "_pi": True}


def entry(m, ts):
    """pi 的一条 message 换成 claude 的内容块：toolCall -> tool_use，toolResult -> 用户侧 tool_result。"""
    role, c = m.get("role"), m.get("content")
    if role == "toolResult":
        return "user", [{"type": "tool_result", "tool_use_id": m.get("toolCallId"), "content": c,
                         "is_error": bool(m.get("isError"))}], ts
    if role == "assistant" and isinstance(c, list):
        c = [tool(b) if isinstance(b, dict) and b.get("type") == "toolCall" else b for b in c]
    return (role, c, ts) if role in ("user", "assistant") else None


def is_file(path):
    """按路径形状认 pi 会话文件：<root>/<cwd 编码>/<时间>_<sid>.jsonl，目录名以 -- 包住。"""
    parent = os.path.basename(os.path.dirname(os.path.abspath(path)))
    return parent.startswith("--") and parent.endswith("--") and os.path.basename(path).endswith(".jsonl")


def head_cwd(path):
    """pi 会话首行 session.cwd（末尾记录里没有 cwd）；不是 pi 记录返回 None，不做别的兜底。"""
    if not path:
        return None
    try:
        with open(os.fspath(path), "rb") as f:
            line = f.readline(64 * 1024)
        o = json.loads(line)
    except (OSError, ValueError, TypeError):
        return None
    cwd = o.get("cwd") if isinstance(o, dict) and o.get("type") == "session" else None
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd else None


def call_blocks(o):
    """pi 的 assistant 行 -> [claude 口径的 tool_use 块]（同 tool）；非 pi 行返回空表。"""
    m = o.get("message") if isinstance(o, dict) and isinstance(o.get("message"), dict) else None
    if o.get("type") != "message" or not m or m.get("role") != "assistant":
        return []
    return [tool(b) for b in m.get("content") or [] if isinstance(b, dict) and b.get("type") == "toolCall"]


def result_of(o):
    """pi 的 toolResult 行 -> (toolCallId, (结果块, None))，交给 mirror_tools.pairs 配对；其他行返回 None。"""
    m = o.get("message") if isinstance(o, dict) and isinstance(o.get("message"), dict) else None
    if o.get("type") != "message" or not m or m.get("role") != "toolResult":
        return None
    tid = m.get("toolCallId")
    block = {"type": "tool_result", "tool_use_id": tid, "content": m.get("content"),
             "is_error": bool(m.get("isError"))}
    return tid, (block, None)


def codemode_arg(code):
    """codemode 的一段 JS -> 调用的工具名摘要（只读字符串，不执行）；认不出就压一行原文。"""
    text = code if isinstance(code, str) else ""
    names = list(dict.fromkeys(_JS_NAME.findall(text)))
    return " · ".join(names)[:120] if names else " ".join(text.split())[:120]
