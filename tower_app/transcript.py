"""读 ~/.claude/projects 下的 transcript（jsonl）：会话最后动态。"""
import json, os, glob

PROJECTS = os.path.expanduser("~/.claude/projects")


_cache = {}


def last_activity(session_id):
    """会话最后一条 AI 输出的摘要 + 时间。只读文件尾部，按 mtime 缓存。"""
    hits = glob.glob(f"{PROJECTS}/*/{session_id}.jsonl")
    if not hits:
        return "", 0
    path = hits[0]
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return "", 0
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1], hit[2]

    text, ts = "", 0
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 262144))
            chunk = f.read().decode("utf-8", "replace")
        for line in chunk.split("\n")[1:]:  # 首行可能被截断
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") != "assistant":
                continue
            c = (d.get("message") or {}).get("content")
            if isinstance(c, list):
                c = " ".join(x.get("text", "") for x in c
                             if isinstance(x, dict) and x.get("type") == "text")
            if isinstance(c, str) and c.strip():
                text, ts = c.strip(), d.get("timestamp") or ts
    except OSError:
        return "", 0
    text = " ".join(text.split())[:200]
    _cache[path] = (mtime, text, ts)
    return text, ts
