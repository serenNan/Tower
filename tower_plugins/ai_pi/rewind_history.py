"""rewind_history.py — pi session jsonl：id/parentId 树，沿 leaf 回溯出当前分支的用户消息。

pi 回退不改写文件：旧节点仍在 jsonl 里，只是不在叶路径上，所以不能取「文件末尾几条」。
回退后未发新消息时文件根本不变、leaf 只在进程内存里 —— 真实 leaf 一律由 /tree 屏上光标确认，
确认过的那次结果按 (路径, mtime, size) 缓存，文件一变自动失效。
"""
import json
import os
import re
import threading

_LEAF = {}  # (path, mtime_ns, size) -> leaf id（None = 回退到第一条消息之前）
_LEAF_LOCK = threading.Lock()
SHOWN = 200  # 树上每条只显示前 200 字符（与 pi tree-selector 一致）
QUERY_MAX = 80  # 搜索词前缀长度上限：够唯一辨识，又不至于把整棵树叶筛光


def path(pane):
    import tower_app.features.web.core.mirror_transcript as mirror_transcript
    try:
        return mirror_transcript.transcript_path(pane)
    except (OSError, ValueError):
        return None


def load(pane):
    """-> (entries, by_id) 或 None；只认带 id/parentId 的条目（pi v3 jsonl）。"""
    p = path(pane)
    if not p:
        return None
    entries = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict) and isinstance(o.get("id"), str) and isinstance(o.get("parentId"), (str, type(None))):
                    entries.append(o)
    except OSError:
        return None
    if not entries:
        return None
    return entries, {e["id"]: e for e in entries}


def chain(entries, leaf_id):
    """leaf 沿 parentId 回溯到根，按到根的顺序返回。"""
    by_id = {e["id"]: e for e in entries}
    node, seen, out = by_id.get(leaf_id), set(), []
    while node is not None and node["id"] not in seen:
        seen.add(node["id"])
        out.append(node)
        node = by_id.get(node.get("parentId"))
    return list(reversed(out))


def norm(s):
    return re.sub(r"[\n\t]", " ", s or "").strip()


def text(entry):
    msg = entry.get("message") or {}
    c = msg.get("content")
    if isinstance(c, str):
        return c.strip()
    if isinstance(c, list):
        return "\n".join(str(b.get("text") or "") for b in c if isinstance(b, dict) and b.get("type") == "text").strip()
    return ""


def display(entry):
    """列表里给网页看的文本：前 200 字符、换行压成空格。"""
    return norm(text(entry)[:SHOWN])


def searchable(entry):
    """pi 原生搜索字段（`tree-selector.js: getSearchableText`）里的 content 部分，原样不动。

    native 是 `extractContent()` = **多个 text 块直接相连**、**不归一化换行/tab**、再 `slice(0,200)`。
    这里必须逐字对齐：多压一个空格、多补一个分隔符，`includes` 就可能恒不匹配。
    """
    msg = entry.get("message") or {}
    c = msg.get("content")
    if isinstance(c, str):
        raw = c
    elif isinstance(c, list):
        raw = "".join(str(b.get("text") or "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    else:
        raw = ""
    return raw[:SHOWN]


def query(entry):
    """给 pi 原生筛选用的**单行**搜索词：必须是 `searchable()` 原串的连续子串。

    pi 的 searchQuery 按空白切 token 后逐个 `includes`（不归一化），所以：
    1. 只在 searchable 原串里找一个**不含控制字符**的连续片段，绝不跨换行/tab 拼接；
    2. 片段内部普通空格原样保留（切成多 token 也都在同一片段里，仍是命中）；
    3. 取最长片段，超长才截前缀（太长会把整屏筛空、也没必要）。
    找不到干净片段返回 None —— 由上层 409，不硬搜。
    """
    raw = searchable(entry)
    if not raw:
        return None
    best = ""
    for seg in re.split(r"[\x00-\x1f\x7f]+", raw):
        seg = seg.strip()
        if len(seg) > len(best):
            best = seg
    return best[:QUERY_MAX] or None


def is_user(entry):
    msg = entry.get("message") or {}
    return (entry.get("type") == "message" and isinstance(msg, dict) and msg.get("role") == "user"
            and bool(text(entry)))


def row_text(entry):
    """这条记录在树屏上的那一行（含角色前缀）；认不出的形状返回 None。"""
    if entry.get("type") != "message":
        return None
    msg = entry.get("message") or {}
    role = msg.get("role")
    shown = display(entry)
    if role == "user":
        return "user: " + shown if shown else None
    if role != "assistant":
        return None
    if shown:
        return "assistant: " + shown
    if msg.get("stopReason") == "aborted":
        return "assistant: (aborted)"
    if msg.get("errorMessage"):
        return "assistant: " + norm(str(msg["errorMessage"]))[:80]
    return "assistant: (no content)"


def same(shown, want):
    """屏上行可能被终端宽度裁掉尾部：短的按前缀认，太短（<8）不认，避免误配。"""
    if want is None:  # row_text 对非消息条目（model_change 等）返回 None：它们不在树屏上，不匹配任何行
        return False
    return shown == want or (bool(shown) and want.startswith(shown) and len(shown) >= 8)


def match(shown, cand):
    """屏上一行 -> cand 里唯一对应的条目。先认完全相等；没有才按前缀（终端可能裁尾）。
    完全相等有两条以上、或前缀不唯一，一律 None —— 重复文本不猜。"""
    exact = [e for e in cand if row_text(e) == shown]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    pre = [e for e in cand if same(shown, row_text(e))]
    return pre[0] if len(pre) == 1 else None


def leaf(pane, entries):
    """缓存里确认过的 leaf（文件没变时）；否则记录末端。只用于不读屏的列表接口。"""
    by_id = {e["id"]: e for e in entries}
    p = path(pane)
    if p:
        try:
            st = os.stat(p)
            key = (p, st.st_mtime_ns, st.st_size)
            with _LEAF_LOCK:
                if key in _LEAF:
                    hit = _LEAF[key]
                    if hit is None or hit in by_id:
                        return hit
        except OSError:
            pass
    return entries[-1]["id"]


def remember(pane, leaf_id):
    p = path(pane)
    if not p:
        return
    try:
        st = os.stat(p)
    except OSError:
        return
    with _LEAF_LOCK:
        _LEAF[(p, st.st_mtime_ns, st.st_size)] = leaf_id


def history(pane):
    """-> [{"i","id","text","sel","cur"}]：当前分支上的用户消息，旧到新；读不到返回 []。"""
    data = load(pane)
    if not data:
        return []
    entries, _ = data
    users = [e for e in chain(entries, leaf(pane, entries)) if is_user(e)]
    return [{"i": i, "id": e["id"], "text": display(e), "sel": False, "cur": False} for i, e in enumerate(users)]
