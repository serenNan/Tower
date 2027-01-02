"""step_rows.py — Antigravity transcript_full.jsonl 行 -> Claude 形状的 dict，让既有解析/工具卡/摘要复用。

agy 的记录是**逐步追加、不可变**的（没有 gemini 那种 $patch/$rewindTo/同 id 覆盖），一行一步：
  USER_EXPLICIT/USER_INPUT     用户输入（content 里包 <USER_REQUEST>…</USER_REQUEST>）
  MODEL/PLANNER_RESPONSE       模型输出；content 是文字、thinking 是思考、tool_calls 是这一步发起的调用
  MODEL/GENERIC                工具结果（content 里是 Created At/Completed At + 结果正文）
  SYSTEM/SYSTEM_MESSAGE        系统注入的提醒，用户没发过，不显示

工具结果在 GENERIC 里只有文本、不带宽泛的 id，所以按**前一条 PLANNER_RESPONSE 的 tool_calls 顺序**配对：
一步里 N 个调用对应后面紧跟的一条 GENERIC（多调用时 GENERIC 里按调用顺序拼接）。配对不上的 GENERIC 丢弃。
未知 type / 缺字段 / 坏结构一律跳过不报错。"""
import json
import os
import re

from tower_app.features.sessions.bgtasks import timeline

TOOLS = {"run_command": "Bash", "read_file": "Read", "write_file": "Write", "replace_file_content": "Edit",
         "multi_replace_file_content": "Edit", "list_directory": "Glob", "grep_search": "Grep",
         "search_web": "WebSearch", "read_url": "WebFetch", "browser_navigate": "WebFetch",
         "swarm": "Task", "update_plan": "TodoWrite", "update_steps": "TodoWrite",
         "ask_question": "AskUserQuestion", "run_workflow": "Task",
         "view_file": "Read", "codebase_search": "Grep",
         "edit_file": "Edit", "call_mcp_tool": "MCP", "invoke_subagent": "Task",
         "manage_task": "manage_task", "send_message": "SendMessage", "manage_subagents": "manage_subagents"}
KEYS = {"Path": "file_path", "path": "file_path", "absolute_path": "file_path", "TargetFile": "file_path",
        "StartLine": "offset", "EndLine": "limit", "CommandLine": "command", "command_line": "command",
        "DirectoryPath": "path", "SearchPath": "path", "Target": "old_string", "Replacement": "new_string",
        "Content": "content", "toolSummary": "description"}
STEP_ST = {"done": "completed", "in_progress": "in_progress", "pending": "pending"}
OK = {"DONE", "SUCCESS", "OK", "RUNNING"}  # RUNNING：命令转到后台接着跑，不是失败
REQ = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
META = re.compile(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>|<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", re.S)
STAMP = re.compile(r"^(?:Created At|Completed At): .*$", re.M)


def is_record(o):
    return isinstance(o, dict) and isinstance(o.get("step_index"), int) and isinstance(o.get("type"), str) \
        and o.get("source") in ("USER_EXPLICIT", "MODEL", "SYSTEM")


def _clean_user(text):
    """用户输入被 agy 包了请求/时间/设置变更三段：只留请求正文。"""
    m = REQ.search(text)
    body = m.group(1) if m else META.sub("", text)
    return body.strip()


def _tool_use(tc, mid, n):
    args = dict(tc["args"]) if isinstance(tc.get("args"), dict) else {}
    for old, new in KEYS.items():
        if old in args and new not in args:
            args[new] = args.pop(old)
    name = str(tc.get("name") or "")
    mapped = TOOLS.get(name, name)
    if name == "edit_file" and isinstance(args.get("Edits"), list):
        mapped = "MultiEdit"
        args["edits"] = [{"old_string": str(e.get("Target") or ""), "new_string": str(e.get("Replacement") or "")}
                         for e in args["Edits"] if isinstance(e, dict)]
    elif name == "update_steps" and isinstance(args.get("steps"), list):
        args["todos"] = [{"content": str(s.get("title") or ""), "status": STEP_ST.get(str(s.get("status") or ""), "pending")}
                         for s in args["steps"] if isinstance(s, dict) and s.get("title")]
    elif name == "ask_question" and isinstance(args.get("questions"), list):
        qs = []
        for q in args["questions"]:
            if not isinstance(q, dict):
                continue
            opts = [{"label": str(o)} for o in (q.get("options") or []) if o is not None]
            qs.append({"question": str(q.get("question") or ""), "multiSelect": bool(q.get("is_multi_select")), "options": opts})
        args["questions"] = qs
    elif name == "invoke_subagent":
        if "description" not in args:
            args["description"] = str(args.get("Role") or args.get("TypeName") or "subagent")
        if "model" not in args and args.get("Model") and args.get("Model") != "inherit":
            args["model"] = str(args["Model"])
    elif name == "run_workflow" and "description" not in args:
        args["description"] = str(args.get("Description") or "workflow")
    return {"type": "tool_use", "id": f"{mid}:t{n}", "name": mapped, "input": args, "_agy": True}


def _result_text(content):
    """GENERIC 的正文前面挂了两行时间戳，去掉；剩下的就是工具输出。"""
    return STAMP.sub("", content).strip() if isinstance(content, str) else ""


def normalize(objs):
    """整份 objs -> Claude 形状；里面没有 agy 记录（别的 runtime 的文件）原样返回同一个列表。"""
    recs = [o for o in objs if is_record(o) or o.get("type") == timeline.ROW]
    if not any(is_record(o) for o in recs):
        return objs
    out, pending = [], []  # pending: 当前 PLANNER_RESPONSE 里还没配到结果的 tool_use（FIFO 队列）
    for o in recs:
        if o["type"] == timeline.ROW:  # 我们自己插的后台命令结束行，不是 agy 的步骤
            out.append(o)
            continue
        src, typ = o.get("source"), o.get("type")
        mid = f"agy-{o['step_index']}"
        ts = o.get("created_at")
        if src == "USER_EXPLICIT" and typ == "USER_INPUT":
            pending = []
            content = o.get("content")
            text = _clean_user(content) if isinstance(content, str) else ""
            if text:
                out.append({"type": "user", "uuid": mid, "timestamp": ts,
                            "message": {"role": "user", "content": text}})
            continue
        if src == "MODEL" and typ == "PLANNER_RESPONSE":
            blocks = []
            if isinstance(o.get("thinking"), str) and o["thinking"].strip():
                blocks.append({"type": "thinking", "thinking": o["thinking"].strip(), "_agy": True})
            if isinstance(o.get("content"), str) and o["content"].strip():
                blocks.append({"type": "text", "text": o["content"].strip()})
            calls = o.get("tool_calls")
            calls = [tc for tc in calls if isinstance(tc, dict)] if isinstance(calls, list) else []
            blocks += [_tool_use(tc, mid, n) for n, tc in enumerate(calls)]
            if blocks:
                out.append({"type": "assistant", "uuid": mid, "timestamp": ts,
                            "message": {"role": "assistant", "content": blocks}})
            pending = [{"id": f"{mid}:t{n}", "name": tc.get("name") or ""} for n, tc in enumerate(calls)]
            continue
        if src == "MODEL" and typ == "GENERIC":
            text = _result_text(o.get("content"))
            if not pending:
                continue
            cur = pending.pop(0)
            if not text:
                continue
            out.append({"type": "user", "uuid": f"{mid}:r", "timestamp": ts, "message": {"role": "user", "content":
                        [{"type": "tool_result", "tool_use_id": cur["id"], "content": text,
                          "is_error": str(o.get("status") or "").upper() not in OK}]}})
            continue
        pending = []  # 结果只配给相邻的连续 GENERIC
    return out


SID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
EFFORT = ("xhigh", "high", "medium", "low", "minimal", "max", "thinking")  # 模型名尾部的档位词，长的在前


def valid(sid):
    return isinstance(sid, str) and bool(SID.fullmatch(sid))


_TAIL = (".system_generated", "logs", "transcript_full.jsonl")


def transcript_sid(path):
    """`.../brain/<sid>/.system_generated/logs/transcript_full.jsonl` -> sid；形状不对返回 None。"""
    try:
        parts = os.path.normpath(os.fspath(path)).split(os.sep)
    except TypeError:
        return None
    if tuple(parts[-3:]) != _TAIL or len(parts) < 5 or parts[-5] != "brain":
        return None
    return parts[-4] if valid(parts[-4]) else None


def is_transcript(path):
    """是不是 agy 的 transcript_full.jsonl（路径形状认，不读盘）。"""
    return transcript_sid(path) is not None


def split_model(model):
    """gemini-3.8-flash-high -> ("gemini-3.8-flash", "high")；尾部不是档位词就 (原名, "")。

    agy 把档位并在模型名里（同一个 --model 参数），看板想把它当独立的「思考」展示，所以这里拆开。
    """
    m = str(model or "")
    parts = m.rsplit("-", 1)
    if len(parts) == 2 and parts[1].lower() in EFFORT:
        return parts[0], parts[1].lower()
    return m, ""
