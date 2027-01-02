#!/usr/bin/env python3
"""branch_guard.py — PreToolUse(Bash) hook：拒绝在工作树里切/建分支。

拦 `git checkout <分支>`、`git checkout -b`、`git switch`（含 `git -C <dir>`、`&&`/`;` 串联、`bash -c` 嵌套；只看命令位置，`echo`/`grep` 里提到不算）；
放行带 `--` 的 `git checkout [<来源>] -- <文件>`（只还原文件，不切分支）。用户真要切，在提示框用 `!` 自己跑（不过 hook）。
只用标准库；任何异常静默放行（exit 0、无输出），不影响宿主。
"""
import json
import re
import shlex
import sys

REASON = "全局规则禁止在当前工作树切/建分支（并发会话共享工作树）。改代码用 EnterWorktree；确需切换请让用户用 `!` 自己执行。"
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
GIT_OPTS_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def _git_sub(tokens):
    """tokens 从 git 之后开始 -> (子命令, 其余参数)；跳过 git 全局选项。"""
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in GIT_OPTS_WITH_ARG:
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            return tok, tokens[i + 1:]
    return "", []


PREFIX_CMDS = {"sudo", "env", "command", "exec", "time", "nohup", "nice"}
SHELLS = {"bash", "sh", "zsh"}


def _command_tokens(tokens):
    """跳过 VAR=值 赋值和 sudo/env 这类前缀，返回真正执行的命令及其参数。"""
    tokens = [t.lstrip("(") for t in tokens if t.strip("()")]
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "timeout":
            i += 2  # timeout <时长> <命令>
        elif tok in PREFIX_CMDS or ("=" in tok.split("/")[0] and not tok.startswith("-")):
            i += 1
        else:
            break
    return tokens[i:]


def segment_blocked(segment, depth=0):
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()
    tokens = _command_tokens(tokens)
    if not tokens:
        return False
    prog = tokens[0].rsplit("/", 1)[-1]
    if prog in SHELLS and depth < 3:
        for i, tok in enumerate(tokens[1:-1], 1):
            if tok.startswith("-") and "c" in tok:
                return blocked(tokens[i + 1], depth + 1)
        return False
    if prog != "git":
        return False
    sub, rest = _git_sub(tokens[1:])
    if sub == "switch":
        return True
    if sub == "checkout":
        return "--" not in rest
    return False


def blocked(command, depth=0):
    return any(segment_blocked(seg, depth) for seg in SEGMENT_SPLIT.split(command or ""))


def main():
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return
        command = (event.get("tool_input") or {}).get("command", "")
        if blocked(command):
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": REASON,
            }}, ensure_ascii=False))
    except Exception:
        return


if __name__ == "__main__":
    main()
