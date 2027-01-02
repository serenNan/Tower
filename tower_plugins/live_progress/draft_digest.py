"""draft_digest.py — 旁路写进度面板用的「轮摘要」：把 transcript 压成喂模型的几千字输入。
一轮 = 一条真人/其他会话发来的话 + 助手到下一条话之前做的事。复用 mirror_transcript 的读尾、_entry、_texts、_classify。
支持 claude、pi（_entry 已把 pi toolCall 归成 tool_use）和 codex（function_call / custom_tool_call 行在这里单独抽成工具摘要）。"""
import json
import re

from tower_app.features.sessions.todo.draft_redact import redact
from tower_app.features.web.chat import mirror_tools
from tower_app.features.web.core import mirror_transcript as mt

HEAD_BYTES = 256 * 1024
TAIL_BYTES = 8 * 1024 * 1024
SKIP_TOOLS = ("todo_write", "todo_read", "TodoWrite", "TaskCreate", "TaskUpdate")  # 按名字结尾匹配（含 mcp__tower__ / 旧 mcp__tower-todo__ 前缀）  # 旧写手自己的清单调用，不当素材
ARGS = ("file_path", "path", "description", "command", "pattern", "query", "url", "prompt", "to", "subject")
AWAIT = re.compile(r"AWAITING\s*[:：]\s*(.*)", re.S)
NOISE = mt.NOTICES  # 系统通知，不算助手回复
LIMITS = dict(first=300, user=220, reply=380, await_=220, tools=170, turns=4)


def cut(s, n):
    s = re.sub(r"\s+", " ", redact(s)).strip()  # 先脱敏再截断，密钥不会被截成半截漏出去
    return s if len(s) <= n else s[: n - 1] + "…"


def _tool_line(b):
    """一个 tool_use 块 -> 「名字 关键参数」一小段。"""
    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
    key = next((str(inp[k]) for k in ARGS if inp.get(k)), "")
    key = key.rsplit("/", 1)[-1] if "/" in key and " " not in key else key
    return f'{str(b.get("name") or "?").replace("mcp__", "")} {cut(key, 40)}'.strip()


CODEX_CALLS = ("function_call", "custom_tool_call", "local_shell_call")
CODEX_CMD = re.compile(r'cmd\s*:\s*"((?:[^"\\]|\\.)*)"')


def _codex_tool(p):
    """codex 的 function_call / custom_tool_call -> 「名字 关键参数」；todo 自己的调用返回 None。"""
    name = str(p.get("name") or p.get("type"))
    if name.endswith(SKIP_TOOLS):
        return None
    raw = p.get("input") if isinstance(p.get("input"), str) else p.get("arguments")
    key = ""
    if isinstance(raw, str):
        m = CODEX_CMD.search(raw)
        if m:
            key = m.group(1)
        else:
            try:
                args = json.loads(raw)
            except ValueError:
                args = None
            if isinstance(args, dict):
                key = next((" ".join(map(str, v)) if isinstance(v, list) else str(v) for k in ARGS + ("cmd",) if (v := args.get(k))), "")
    key = key.rsplit("/", 1)[-1] if "/" in key and " " not in key else key
    return f"{name} {cut(key, 40)}".strip()


def parse_turns(lines):
    """transcript 行 -> [{"user","reply","await","tools":[...],"ts"}]，按时间序；没有真人话的开头残段丢掉。"""
    turns = []
    for o in mirror_tools.objs(lines):
        p = o.get("payload")
        if o.get("type") == "response_item" and isinstance(p, dict) and p.get("type") in CODEX_CALLS:
            if turns and (line := _codex_tool(p)):
                turns[-1]["tools"].append(line)
            continue
        e = mt._entry(o)
        if not e or e[0] not in ("user", "assistant"):
            continue
        role, content, ts = e
        if role == "user":
            msgs = [c for t in mt._texts(role, content) if (c := mt._classify(role, t)) and c[0] in ("me", "peer")]
            if msgs:
                turns.append({"user": msgs[-1][2], "reply": "", "await": "", "tools": [], "ts": ts})
            continue
        if not turns:
            continue
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and not str(b.get("name")).endswith(SKIP_TOOLS):
                turns[-1]["tools"].append(_tool_line(b))
        texts = [t.strip() for t in mt._texts(role, content) if t.strip() and not t.strip().startswith(NOISE)]
        if texts:
            text = mt.REMINDER.sub("", texts[-1]).strip()
            m = AWAIT.search(text)
            turns[-1]["await"] = m.group(1) if m else ""
            turns[-1]["reply"] = text[: m.start()].strip() if m else text
    return turns


def first_request(path):
    """读文件开头，找最初的用户需求（找不到返回空串）。"""
    with open(path, "rb") as f:
        head = f.read(HEAD_BYTES).split(b"\n")[:-1]  # 末尾可能是半行
    turns = parse_turns(head)
    return turns[0]["user"] if turns else ""


def _tools_summary(tools, n):
    seen, out = {}, []
    for t in tools:
        seen[t] = seen.get(t, 0) + 1
    for t, c in seen.items():
        out.append(f"{t}×{c}" if c > 1 else t)
    return cut("; ".join(out) + (f"（共{len(tools)}次）" if len(tools) > 6 else ""), n)


def build(turns, upto, first="", **kw):
    """turns[:upto+1] 的最近几轮 -> 喂模型的文本。upto 是下标（含）。"""
    lim = {**LIMITS, **kw}
    cur = turns[max(0, upto + 1 - lim["turns"]): upto + 1]
    parts = [f"【最初需求】{cut(first, lim['first'])}"] if first else []
    for i, t in enumerate(cur, 1):
        last = " ←最新一轮" if i == len(cur) else ""
        parts.append(f"【第{i}轮{last}】\n用户：{cut(t['user'], lim['user'])}\n"
                     f"助手回复：{cut(t['reply'], lim['reply']) or '（无文字）'}\n"
                     + (f"AWAITING：{cut(t['await'], lim['await_'])}\n" if t["await"] else "")
                     + f"调用：{_tools_summary(t['tools'], lim['tools']) or '（无）'}")
    return "\n".join(parts)


def digest(path, upto=-1, **kw):
    """transcript 路径 + 到第几轮（下标，-1=最后一轮）-> 输入文本；无轮次返回空串。"""
    lines, _ = mt._tail_lines(path, TAIL_BYTES)
    turns = parse_turns(lines)
    if not turns:
        return ""
    return build(turns, upto % len(turns), first_request(path), **kw)
