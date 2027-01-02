"""oc 的 opencode run 事件、session 查找和临时文件 export。"""
import json, os, subprocess, tempfile
from pathlib import Path

def run_backend(root, message, record, slug):
    # 共用 codex 执行器的子进程与参数封装，延迟导入避免循环依赖。
    from tower_app.features.sessions.runtimes.oc_codex import execute, engine_args
    session = record.get("session")
    cmd = ["opencode", "run", *engine_args(record), "--format", "json", "--dir", str(root)]
    cmd += ["--session", session] if session else ["--title", f"oc-{slug}"]
    if os.environ.get("OC_ATTACH"):
        cmd += ["--attach", os.environ["OC_ATTACH"]]
    cmd.append(message)
    p = execute(root, cmd, float(os.environ.get("OC_TIMEOUT", "540")))
    return parse_events(p.stdout), p.returncode, p.stderr


def json_events(lines):
    """忽略不完整或非 JSON 行，供两种执行器的事件流共用。"""
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def parse_events(stdout):
    """取 session id、最后一条带文本的消息全文、token 合计、错误。"""
    sid, texts, tokens, errors, last_msg = None, {}, 0, [], None
    for ev in json_events(stdout.splitlines()):
        sid = ev.get("sessionID") or sid
        if ev.get("type") == "thread.started":
            sid = ev.get("thread_id") or sid
        part = ev.get("part") or {}
        if ev.get("type") == "text":
            last_msg = part.get("messageID")
            texts.setdefault(last_msg, []).append(part.get("text", ""))
        elif ev.get("type") == "step_finish":
            tokens += (part.get("tokens") or {}).get("total", 0)
        elif ev.get("type") == "item.completed" and ev.get("item", {}).get("type") == "agent_message":
            last_msg = "codex"; texts[last_msg] = [ev["item"].get("text", "")]
        elif ev.get("type") == "turn.completed":
            usage = ev.get("usage") or {}
            tokens += usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
        elif ev.get("type") in ("error", "turn.failed"):
            errors.append(json.dumps(ev.get("error") or ev, ensure_ascii=False)[:300])
    return {"session": sid, "answer": "\n".join(texts.get(last_msg, [])).strip(),
            "tokens": tokens, "errors": errors}


def find_session(root, started):
    from tower_app.features.sessions.runtimes.oc_codex import query
    rows = query(root, ["opencode", "session", "list", "--format", "json"])
    matches = [s for s in rows if Path(s.get("directory", "")).resolve() == root
               and s.get("created", 0) >= started]
    return max(matches, key=lambda s: s["created"])["id"] if matches else None


def export_answer(root, session):
    if not session:
        raise RuntimeError("未找到 opencode session，稍后 --collect")
    with tempfile.TemporaryFile(mode="w+") as f:
        p = subprocess.run(["opencode", "export", session], cwd=root, stdout=f,
                           stderr=subprocess.PIPE, text=True, check=False, timeout=60)
        if p.returncode:
            raise RuntimeError(f"opencode export: {p.stderr.strip() or p.returncode}")
        f.seek(0); data = json.load(f)
    messages = [m for m in data.get("messages", []) if m.get("info", m).get("role") == "assistant"]
    parts = messages[-1].get("parts", []) if messages else []
    error = messages[-1].get("info", messages[-1]).get("error") if messages else None
    return {"session": session, "answer": "\n".join(p.get("text", "") for p in parts
            if p.get("type") == "text").strip(), "tokens": 0, "errors": [error] if error else []}

