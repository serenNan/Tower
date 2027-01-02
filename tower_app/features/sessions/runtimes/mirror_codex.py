"""有明确父子证据的子会话（claude/codex/opencode）：谁真实执行 herdr agent start 谁是父；只读最终回复。"""
import html, json, os, re, shlex, threading, time
from collections import OrderedDict
from functools import lru_cache

import tower_app.features.web.chat.mirror_md as mirror_md
import tower_app.features.sessions.runtimes.mirror_codex_proofs as proof_cache
import tower_app.features.sessions.ai as ai
import tower_app.features.web.home.mirror_docs_index as dix
import tower_app.features.web.chat.mirror_msgcache as mc
from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.core.mirror_transcript import _tail_lines, transcript_path

TAIL, TAIL_MAX = 2 * 1024 * 1024, 16 * 1024 * 1024
ATTACH_TTL = 2.5
KINDS = proof_cache.KINDS
_ATTACH_CACHE, _ATTACH_LOCK = OrderedDict(), threading.Lock()


@lru_cache(maxsize=512)
def _names(command):
    """只认实际 shell 命令中的 herdr agent start（--kind claude/codex/opencode）；引号里的示例和 heredoc 不认。"""
    if not isinstance(command, str) or "<<" in command:
        return set()
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|\n")
        lexer.whitespace, lexer.whitespace_split = " \t\r", True
        tokens = list(lexer)
    except ValueError:
        return set()
    names = set()
    for i in range(len(tokens) - 3):
        if tokens[i:i + 3] != ["herdr", "agent", "start"] or (i and not set(tokens[i - 1]) <= set(";&|\n")):
            continue
        args = tokens[i + 4:]
        args = args[:next((j for j, x in enumerate(args) if set(x) <= set(";&|\n")), len(args))]
        args = args[:args.index("--")] if "--" in args else args  # -- 之后是传给 agent 的参数
        if any(a[7:] in KINDS for a in args if a.startswith("--kind=")) or any(
                args[j] == "--kind" and args[j + 1] in KINDS for j in range(len(args) - 1)):
            names.add(tokens[i + 3])
    return names


def _start_names(command):
    if not isinstance(command, str):
        return set()
    return set(_names(command)) if len(command) <= 16384 else _names.__wrapped__(command)


def _launch_proofs(path):
    """按路径累积证据；mtime/size 只用于识别新增字节，不作缓存键。"""
    return proof_cache.read(path, _start_names, TAIL_MAX)


def _proofs_for(parent, path):
    """父会话是谁就读谁的记录：claude jsonl / 接入插件 started。"""
    if ai.can(parent, "started"):
        return ai.call(parent, "started", path, _start_names)
    return _launch_proofs(path)


def _matches(proof, pane):
    sid = (pane.get("agent_session") or {}).get("value")
    recorded = (proof.get("agent_session") or {}).get("value")
    if recorded:
        return bool(sid) and recorded == sid
    title = proof.get("terminal_title_stripped") or proof.get("terminal_title") or ""
    if sid and sid in title and re.search(r"(?<![\w-])" + re.escape(sid) + r"(?![\w-])", title):
        return True
    # 启动响应有时还没有 sid：agent_name 与 pane 号都对上，或 pane 号与 agent 类型都对上才接受。
    if pane.get("agent_name") and proof.get("name") == pane["agent_name"] and proof.get("pane_id") == pane["pane_id"]:
        return True
    return proof.get("pane_id") == pane["pane_id"] and proof.get("agent") == pane.get("agent")


def _native_helper(pane):
    source = pane.get("thread_source")
    return ((isinstance(source, dict) and any(k in source for k in ("subAgent", "subagent")))
            or source in ("subAgent", "subagent")
            or bool(pane.get("parent_thread_id") and (pane.get("source") == "desktop" or "thread_source" in pane)))


_LEDGER = {}


def _ledger():
    """台账里未关的线 {pane: task}；沿用 dix.by_pane 的读法，文件没变就不重读。"""
    path = dix.tasks_path()
    try:
        stat = os.stat(path)
    except OSError:
        return {}
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _LEDGER.get("key") != key:
        _LEDGER.update(key=key, panes=dix.by_pane())
    return _LEDGER["panes"]


def _drop_cycles(children, owners):
    """A 起 B、B 起 A 这类环：环上的会话都不挂。"""
    parent_of = {c["pane_id"]: o for c, o in zip(children, owners) if o}

    def loops(pid):
        node = parent_of.get(pid)
        for _ in range(len(parent_of)):
            if node is None or node == pid:
                return node == pid
            node = parent_of.get(node)
        return False
    return tuple(None if loops(c["pane_id"]) else o for c, o in zip(children, owners))


def _find_owners(children, parents, paths):
    by_sid = {p["sid"]: p for p in parents.values() if p.get("sid")}
    evidence = [(parent["id"], proof) for parent, path in paths if path for proof in _proofs_for(parent, path)]
    ledger = _ledger() if evidence else {}  # 台账里的线各自顶层，不自动挂到起它的人下面
    attached, owners = set(), []
    for child in children:
        native_parent = child.get("parent_thread_id")
        if _native_helper(child):
            attached.add(child["pane_id"])
        choices = ([by_sid[native_parent]["id"]] if native_parent in by_sid else []) if native_parent else [
            pid for pid, proof in evidence if child["pane_id"] not in ledger and _matches(proof, child)]
        candidates = set(choices) - {child["pane_id"]}
        owner = next(iter(candidates)) if len(candidates) == 1 else None
        owners.append(owner)
        if owner and native_parent:
            attached.add(child["pane_id"])  # 带 parent_thread_id 的原生子线程仍收起
    return _drop_cycles(children, owners), frozenset(attached)


def _ownership(children, parents):
    paths = [(p, transcript_path(p) if p.get("agent") in KINDS else None) for p in parents.values()]
    key = (tuple((p["id"], p.get("sid"), p.get("agent"), path) for p, path in paths),
           tuple((p["pane_id"], p.get("agent"), (p.get("agent_session") or {}).get("value"), p.get("parent_thread_id"),
                  p.get("source"), p.get("agent_name"), "thread_source" in p,
                  json.dumps(p.get("thread_source"), sort_keys=True)) for p in children))
    with _ATTACH_LOCK:
        now = time.monotonic()
        hit = _ATTACH_CACHE.get(key)
        if hit is not None and now - hit[0] < ATTACH_TTL:
            _ATTACH_CACHE.move_to_end(key)
            return hit[1]
        result = _find_owners(children, parents, paths) if children else ((), frozenset())
        _ATTACH_CACHE[key] = (time.monotonic(), result)
        _ATTACH_CACHE.move_to_end(key)
        while len(_ATTACH_CACHE) > 16:
            _ATTACH_CACHE.popitem(last=False)
        return result


def native_helpers(panes, groups):
    """工具自己派的子线程窗口（不单独成行）；只看 herdr 报的字段，不读聊天记录找启动证明。"""
    parents = {p["id"]: p for _, ps in groups for p in ps}
    return _find_owners([p for p in panes if p.get("agent") in KINDS], parents, [])[1]


def _card(parents, p):
    child = dict(parents.get(p["pane_id"]) or {})
    child.setdefault("name", p.get("name") or p.get("label") or p.get("terminal_title_stripped") or p["pane_id"])
    child.setdefault("status", p.get("status") or ("在跑" if p.get("agent_status") == "working" else "空闲"))
    child.update(id=p["pane_id"], sid=(p.get("agent_session") or {}).get("value"), agent=p.get("agent") or "codex")
    return child


def attach(panes, groups):
    """独立 herdr 会话（claude/codex/opencode）不从左栏移除（只返回原生 helper），仅记 owner 供左栏缩进。短缓存只保留归属 ID；每次仍用最新快照构造子任务，避免缓存名称和状态。"""
    parents = {p["id"]: p for _, ps in groups for p in ps}
    for parent in parents.values():
        parent.pop("codex", None)
        parent.pop("owner", None)
    children = [p for p in panes if p.get("agent") in KINDS]
    owners, attached = _ownership(children, parents)
    for p, owner in zip(children, owners):
        if owner is None:
            continue  # 同 tab 只作校验，不能代替严格启动证明。
        child = _card(parents, p)
        parents[owner].setdefault("codex", []).append(child)
        if p["pane_id"] in parents and p["pane_id"] not in attached:
            parents[p["pane_id"]]["owner"] = owner  # 独立 pane：左栏照常列，排在父会话下方缩进
    return set(attached)


def _final(line, boundary=None, index=None):
    """只认最终 agent 消息，工具、推理、commentary 和未知形态全部略过。"""
    try:
        o = json.loads(line)
    except (ValueError, UnicodeError):
        return ""
    if not isinstance(o, dict) or not isinstance(o.get("payload"), dict):
        return ""
    if boundary is not None:
        ordinal = o.get("ordinal", index)
        if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < boundary:
            return ""
    p = o["payload"]
    if o.get("type") == "event_msg" and p.get("type") == "task_complete":
        text = p.get("last_agent_message")
        return text.strip() if isinstance(text, str) else ""
    if p.get("phase") not in ("final", "final_answer"):
        return ""
    if o.get("type") == "event_msg" and p.get("type") == "agent_message":
        text = p.get("message")
        return text.strip() if isinstance(text, str) else ""
    if o.get("type") != "response_item" or p.get("type") != "message" or p.get("role") != "assistant":
        return ""
    content = p.get("content")
    if not isinstance(content, list):
        return ""
    return "\n".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "output_text"
                     and isinstance(b.get("text"), str)).strip()


def _history_boundary(path):
    """首条元信息给出原生 fork 的物理记录边界；未知 fork 边界返回 -1。"""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            meta = json.loads(f.readline(1024 * 1024))
    except (OSError, ValueError, UnicodeError):
        return None
    payload = meta.get("payload") if isinstance(meta, dict) else None
    if not isinstance(payload, dict) or not (payload.get("parent_thread_id") or payload.get("forked_from_id")):
        return None
    boundary = payload.get("subagent_history_start_ordinal")
    return boundary if isinstance(boundary, int) and not isinstance(boundary, bool) and boundary > 0 else -1


def _reply(path, boundary=None):
    if boundary == -1:
        return ""
    tail = TAIL
    while True:
        try:
            lines, whole = _tail_lines(path, tail)
        except OSError:
            return None
        for i in range(len(lines) - 1, -1, -1):
            text = _final(lines[i], boundary, i if whole else None)
            if text:
                return text
        if whole or tail >= TAIL_MAX:
            return ""
        tail *= 2


def details(child):
    """读不到 transcript 时保留 pane 状态；只在文件版本改变后重新解析。"""
    path = transcript_path(child)
    try:
        mt = os.stat(path).st_mtime if path else None
    except OSError:
        mt = None
    boundary = _history_boundary(path) if mt is not None else None
    if boundary is None and _native_helper(child):
        boundary = -1
    codex = child.get("agent", "codex") == "codex"  # 只有 codex 子会话读最终回复；别的 agent 记录格式不同
    reply = mc.get(path, ("codex-final", TAIL, TAIL_MAX, boundary), lambda: _reply(path, boundary)) if mt is not None and codex else None
    return dict(child, mt=mt, reply=reply or "")


def stamp(groups):
    """所有父会话的子 pane 版本：让列表徽标和详情都随现有长轮询唤醒。"""
    parts = []
    for _, ps in groups:
        for p in ps:
            for c in p.get("codex", []):
                path = transcript_path(c)
                try:
                    st = os.stat(path) if path else None
                    version = f"{st.st_mtime_ns}-{st.st_size}" if st else "-"
                except OSError:
                    version = "-"
                parts.append(json.dumps([p["id"], c["id"], c.get("sid"), c["name"], c["status"], path, version]))
    return "|".join(parts)


def render(pane):
    cards = []
    for c in map(details, pane.get("codex", [])):
        mt = time.strftime("%m-%d %H:%M", time.localtime(c["mt"])) + " 更新" if c["mt"] is not None else ""
        run = " codexsub-running" if c["status"] == "在跑" else ""
        reply = f'<div class="in">{mirror_md.render(display(c["reply"]))}</div>' if c["reply"] else ""
        cards.append(f'<article class="codexsub-card"><b>{html.escape(c["name"])}</b>'
                     f'<div class="codexsub-meta"><span class="codexsub-state{run}">{c["status"]}</span><time>{mt}</time></div>{reply}</article>')
    return "".join(cards)
