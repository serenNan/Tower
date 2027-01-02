"""真实工具调用里"限定的字面量单命令"创建 worktree -> 归属声明（不产出 cwd 语义）。

只认 `git [-C <绝对 repo>] worktree add [-b <branch>] <绝对 path> [<start>]` 这一种形态；
变量、插值、管道、多命令、`sh -c` 包装、重定向、未闭合引号一律整体拒绝（fail closed）。
不执行、不展开、不解释命令；不读命令输出、echo、文档样例或注释里的文本。

成功证据必须按 call/result 精确配对：
- Claude：`tool_use`(Bash) 与同 `tool_use_id` 的 `tool_result`，且 `is_error` 为假；
- Codex：`custom_tool_call`(exec) 与同 `call_id` 的 `custom_tool_call_output`，成功判定取自同轮
  `item_completed` 的 `CommandExecution`（`status=="completed"` 且 `exit_code==0`，`command` 数组里
  必须含同一条命令）。配对不唯一或缺证据就整条丢弃，不降门槛。
"""
import json
import os
import shlex

import tower_plugins.git_changes.mirror_git_execparse as execparse

KNOWN = {"git"}
GIT_PREFIX = {"--no-optional-locks", "--no-pager"}
METACHARS = ("|", "&", ";", "$", "`", ">", "<", "\\", "\n", "\r", "{", "}")


def _abs(value):
    return isinstance(value, str) and value.startswith("/") and "\0" not in value and len(value) < 4096


def _plain(tokens):
    """所有 token 必须是朴素字面量：没有元字符、没有未消化的引号、没有空白折叠痕迹。"""
    for token in tokens:
        if not isinstance(token, str) or not token or any(ch in token for ch in METACHARS):
            return False
    return True


def parse(command):
    """-> [{repo, worktree, branch, start}]（只含能静态确认的字段）；不合格返回 []。"""
    if not isinstance(command, str) or not command.strip() or len(command) > 8192:
        return []
    if any(ch in command for ch in METACHARS):
        return []
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return []  # 未闭合引号
    if not tokens or tokens[0] not in KNOWN or not _plain(tokens):
        return []
    i, repo = 1, ""
    while i < len(tokens) and tokens[i].startswith("-"):
        flag = tokens[i]
        if flag == "-C":                      # 只允许 git -C <绝对路径> 这一种取值型前置
            if i + 1 >= len(tokens) or not _abs(tokens[i + 1]):
                return []
            repo, i = os.path.normpath(tokens[i + 1]), i + 2
            continue
        if flag not in GIT_PREFIX:
            return []
        i += 1
    if i + 2 > len(tokens) or tokens[i] != "worktree" or tokens[i + 1] != "add":
        return []
    return _tail(tokens[i + 2:], repo)


def _tail(tokens, repo):
    """`[-b branch] <path> [start]` 部分；只接受这一种顺序与数量。"""
    i, branch = 0, ""
    if i < len(tokens) and tokens[i] == "-b":
        if i + 1 >= len(tokens) or not tokens[i + 1] or tokens[i + 1].startswith("-"):
            return []
        branch, i = tokens[i + 1], i + 2
    if i >= len(tokens) or not _abs(tokens[i]):
        return []
    path, i = os.path.normpath(tokens[i]), i + 1
    start = tokens[i] if i < len(tokens) else ""
    if i + 1 < len(tokens) or start.startswith("-"):
        return []
    return [{"repo": repo, "worktree": path, "branch": branch, "start": start}]


def _norm(text):
    """把 `git -C <repo> ...` 归一成可比较签名：只看结构，不看引号差异。"""
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError:
        return ""
    return "\0".join(tokens)


def _exec_items(lines):
    """逐个产出 Codex 的 CommandExecution 完成条目（只认 item_completed）。"""
    for raw in lines:
        try:
            o = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(o, dict) or o.get("type") != "event_msg":
            continue
        pl = o.get("payload")
        item = pl.get("item") if isinstance(pl, dict) and pl.get("type") == "item_completed" else None
        if isinstance(item, dict) and item.get("type") == "CommandExecution":
            yield item


def _sig_of(item):
    """完成的命令 -> 归一签名；没有命令就是空串。"""
    command = item.get("command")
    return _norm(command[-1] if isinstance(command, list) and command else "")


def completions(lines):
    """-> {签名: 成功次数}；只统计 status/exit_code 明确成功的 CommandExecution。"""
    ok = {}
    for item in _exec_items(lines):
        if item.get("status") != "completed" or item.get("exit_code") != 0:
            continue
        sig = _sig_of(item)
        if sig:
            ok[sig] = ok.get(sig, 0) + 1
    return ok


def failures(lines):
    """-> {签名}：明确失败的创建调用（status failed 或 exit_code 非 0），这些是终局，不留待配对。"""
    bad = set()
    for item in _exec_items(lines):
        if item.get("status") == "completed" and item.get("exit_code") == 0:
            continue
        sig = _sig_of(item)
        if sig:
            bad.add(sig)
    return bad


def _results(lines, failed):
    """Claude tool_use_id -> 是否出错；Codex call_id -> 是否有 output。"""
    seen = {}
    for raw in lines:
        try:
            o = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(o, dict):
            continue
        m = o.get("message")
        if o.get("type") == "user" and isinstance(m, dict) and isinstance(m.get("content"), list):
            for b in m["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id"):
                    seen[b["tool_use_id"]] = not b.get("is_error")
        if o.get("type") == "response_item":
            pl = o.get("payload")
            if isinstance(pl, dict) and pl.get("type") == "custom_tool_call_output" and pl.get("call_id"):
                seen[pl["call_id"]] = True
    return seen


def _claude_calls(lines):
    out = []
    for raw in lines:
        try:
            o = json.loads(raw)
        except (ValueError, TypeError):
            continue
        m = o.get("message")
        if o.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if not isinstance(b, dict) or b.get("type") != "tool_use":
                continue
            inp = b.get("input")
            cmd = inp.get("command") if isinstance(inp, dict) else None
            if b.get("name") in ("Bash", "bash") and isinstance(cmd, str):
                out.append((b.get("id"), cmd, raw))
    return out


def _codex_calls(lines):
    out = []
    for raw in lines:
        try:
            o = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if o.get("type") != "response_item":
            continue
        pl = o.get("payload")
        if not isinstance(pl, dict) or pl.get("type") != "custom_tool_call" or pl.get("name") != "exec":
            continue
        text = pl.get("input")
        if not isinstance(text, str) or len(text) > 4 * 1024 * 1024:
            continue
        for cmd in _exec_cmds(text):
            out.append((pl.get("call_id"), cmd, raw))
    return out


def _exec_cmds(text):
    """从 exec JS 里取 `tools.exec_command({cmd:"…"})` 的静态字面量；动态实参不认。"""
    out = []
    needle = "tools.exec_command("
    for at in execparse._code_spans(text):  # 复用代码区扫描（跳过字符串/注释）
        if not text.startswith(needle, at):
            continue
        i = at + len(needle) - 1          # 指向 '('，用它找配对的 ')'
        if execparse._closing(text, i) < 0:  # 括号不配对：整段不可静态确认
            continue
        if text[i + 1:i + 2] != "{":
            continue
        end = execparse._closing(text, i + 1, "{", "}")
        value = execparse._write_path(text[i + 1:end + 1], "cmd")
        if isinstance(value, str):
            out.append(value)
    return out


def _ambiguous(calls, lines):
    """同签名出现多个 call_id，或匿名完成记录多于一条 -> 无法唯一配对，整签名拒。

    Codex 的 item_completed 不带 call_id，只能按命令签名配；一条成功绝不允许
    同时算给两次调用，也不靠猜顺序把失败/成功分开。
    """
    ids, done = {}, {}
    for call_id, cmd, _ in calls:
        sig = _norm(cmd)
        if sig:
            ids.setdefault(sig, set()).add(call_id or "")
    for item in _exec_items(lines):
        sig = _sig_of(item)
        if sig:
            done[sig] = done.get(sig, 0) + 1
    return {s for s, v in ids.items() if len(v) > 1 or done.get(s, 0) > 1}


def split(lines):
    """-> (事件, 待配对行)；待配对 = 尚无成功完成证据的工作树创建调用原文，供上层有界保留。

    调用、输出、完成常分三次落盘（读增量时只看到其中几行），把未决调用交回去，
    下一轮和新行一起重算才能配上；这不是缓存原文，只留创建调用本身。
    只有成功证据到齐才算终局；显式失败（is_error / exit_code 非 0）也是终局，不留。
    """
    if not lines:
        return [], []
    ok = completions(lines)
    bad = failures(lines)
    results = _results(lines, None)
    codex = _codex_calls(lines)
    amb = _ambiguous(codex, lines)
    out, waiting = [], []
    for kind, source in (("claude", _claude_calls(lines)), ("codex", codex)):
        for call_id, cmd, raw in source:
            hits = parse(cmd)
            if not hits:
                continue                     # 不是工作树创建调用：既不算证据也不留
            if kind == "codex":
                sig = _norm(cmd)
                if sig in amb:
                    continue                 # 配对不唯一：不好也不留，安全回落
                if sig in bad:
                    continue                 # 显式失败是终局，不留
                if sig not in ok:
                    waiting.append(raw)      # 输出到了但成功完成证据没到：仍算未决
                    continue
            elif not call_id or results.get(call_id) is None:
                waiting.append(raw)          # 结果还没落盘：留着下轮再配
                continue
            elif results.get(call_id) is not True:
                continue                     # 失败的调用是终局，不留
            out.extend(hits)
    return out, list(dict.fromkeys(waiting))  # 未决原文去重，避免反复累积


def events(lines):
    """尾部/区间行 -> [{repo, worktree, branch, start}]；每项都已按成功证据过滤。"""
    return split(lines)[0]
