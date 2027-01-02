"""性能对照使用的旧归属算法快照；只供测试，不进入生产调用。"""
import json, re, shlex
import tower_app.features.web.chat.mirror_msgcache as mc
from tower_app.features.web.core.mirror_transcript import _tail_lines, transcript_path
TAIL_MAX = 16 * 1024 * 1024

def _start_names(command):
    """只认实际 shell 命令中的 herdr agent start；引号里的示例和 heredoc 不认。"""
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
        if "--kind=codex" in args or any(args[j:j + 2] == ["--kind", "codex"] for j in range(len(args))):
            names.add(tokens[i + 3])
    return names

def _launch_proofs(path):
    """配对主 Claude 的 Bash 调用和成功 agent_started JSON；不接受普通聊天引用。"""
    try:
        lines = _tail_lines(path, TAIL_MAX)[0]
    except OSError:
        return []
    calls, proofs = {}, []
    for line in lines:
        try:
            o = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(o, dict) or o.get("isSidechain"):
            continue
        message = o.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if o.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Bash":
                calls[b.get("id")] = _start_names((b.get("input") or {}).get("command"))
            if o.get("type") != "user" or b.get("type") != "tool_result" or b.get("is_error") or not calls.get(b.get("tool_use_id")):
                continue
            text = b.get("content")
            if isinstance(text, list):
                text = "\n".join(x.get("text", "") for x in text if isinstance(x, dict) and x.get("type") == "text")
            for raw in text.splitlines() if isinstance(text, str) else []:
                try:
                    response = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(response, dict) or response.get("error"):
                    continue
                result = response.get("result") or {}
                if not isinstance(result, dict):
                    continue
                agent = result.get("agent") or {}
                if (isinstance(agent, dict) and result.get("type") == "agent_started"
                        and agent.get("agent") == "codex" and agent.get("name") in calls[b["tool_use_id"]]):
                    proofs.append(agent)
    return proofs

def _matches(proof, pane):
    sid = (pane.get("agent_session") or {}).get("value")
    recorded = (proof.get("agent_session") or {}).get("value")
    if recorded:
        return bool(sid) and recorded == sid
    title = proof.get("terminal_title_stripped") or proof.get("terminal_title") or ""
    if sid and re.search(r"(?<![\w-])" + re.escape(sid) + r"(?![\w-])", title):
        return True
    # 启动响应有时还没有 sid，只有当前管理器同时提供相同 agent_name 才接受。
    return bool(pane.get("agent_name")) and proof.get("name") == pane["agent_name"] and proof.get("pane_id") == pane["pane_id"]

def _native_helper(pane):
    source = pane.get("thread_source")
    return ((isinstance(source, dict) and any(k in source for k in ("subAgent", "subagent")))
            or source in ("subAgent", "subagent")
            or bool(pane.get("parent_thread_id") and (pane.get("source") == "desktop" or "thread_source" in pane)))

def attach(panes, groups):
    """挂明确父子关系，返回应从独立列表移除的 ID；确证原生子任务缺父时也不冒充独立。"""
    parents = {p["id"]: p for _, ps in groups for p in ps}
    by_sid = {p["sid"]: p for p in parents.values() if p.get("sid")}
    for parent in parents.values():
        parent.pop("codex", None)
        parent.pop("owner", None)
    children = [p for p in panes if p.get("agent") == "codex"]
    evidence = []
    if children:
        for parent in parents.values():
            path = transcript_path(parent) if parent.get("agent") == "claude" else None
            if path:
                proofs = mc.get(path, ("codex-parentage", TAIL_MAX), lambda: _launch_proofs(path)) or []
                evidence.extend((parent, proof) for proof in proofs)
    attached = set()
    for p in children:
        native_parent = p.get("parent_thread_id")
        if _native_helper(p):
            attached.add(p["pane_id"])
        choices = ([by_sid[native_parent]] if native_parent in by_sid else []) if native_parent else [
            parent for parent, proof in evidence if _matches(proof, p)]
        owners = {parent["id"]: parent for parent in choices if parent["id"] != p["pane_id"]}
        if len(owners) != 1:
            continue
        parent = next(iter(owners.values()))
        child = dict(parents.get(p["pane_id"]) or {})
        child.setdefault("name", p.get("name") or p.get("label") or p.get("terminal_title_stripped") or p["pane_id"])
        child.setdefault("status", p.get("status") or ("在跑" if p.get("agent_status") == "working" else "空闲"))
        child.update(id=p["pane_id"], sid=(p.get("agent_session") or {}).get("value"), agent="codex")
        parent.setdefault("codex", []).append(child)
        if native_parent:
            attached.add(p["pane_id"])
        elif p["pane_id"] in parents:
            parents[p["pane_id"]]["owner"] = parent["id"]
    return attached
