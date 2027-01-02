#!/usr/bin/env python3
"""chrome_guard.py — PreToolUse(Bash) hook：拒绝用日常 Chrome 跑无窗口测试。

无窗口实例和用户的 Chrome 是同一个应用：它在跑（或被掐断后残留）时，点程序坞图标只会切到它，用户打不开 Chrome。
拦两种：命令里直接带 --headless 起日常 Chrome；node/python 跑的代码（命令内联或脚本文件）用 Playwright 选了日常 Chrome 又没写 headless: false。
只看命令本身和它直接跑的脚本，不追 import；漏网的残留由 mirror_heavy_guard 清理。
放行开窗口的和 connect_over_cdp。只用标准库；任何异常静默放行（exit 0、无输出），不影响宿主。
"""
import json
import os
import re
import sys
from pathlib import Path

SHELL = Path(__file__).resolve().parents[4] / "tests/tools/playwright_shell.mjs"
REASON = ("不能用日常 Chrome 跑无窗口测试：它会占住用户的 Chrome 图标，脚本被掐断还会残留，害用户打不开 Chrome。"
          "Playwright 去掉 channel: 'chrome'，改用缓存的 headless shell：executablePath 取 "
          f"`node {SHELL}` 打印的 shell。"
          "脚本先单独改好，再另起一条命令跑。")
EXE = r"/Applications/Google\\? Chrome\.app/Contents/MacOS/Google\\? Chrome"
JS, PY = r"(?:node|bun|tsx)", r"python[\d.]*"
START = r"(?:^|[\s;&|(/'\"])"
# 命令位置上的日常 Chrome（行首、分隔符、VAR=值 或 timeout 这类前缀之后），同一段里带 --headless
DIRECT = re.compile(rf"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*(?:(?:env|exec|nice|nohup|time|timeout|tower-test)\s[^;&|\n]*?)?['\"]?{EXE}['\"]?\s[^;&|\n]*--headless\b")
ANY = re.compile(rf"\b(?:node|bun|tsx|python)|{EXE}")
INLINE_JS = re.compile(rf"{START}{JS}\s(?:[^\n;&|]*\s)?(?:-e|-p|--eval|--print)\s")
INLINE_PY = re.compile(rf"{START}{PY}\s(?:[^\n;&|]*\s)?-c\s")
SCRIPT = re.compile(rf"{START}(?:{JS}|{PY})((?:\s+-[^\s]+)*)\s+['\"]?([^\s'\";|&()<>]+\.(?:cjs|mjs|js|ts|py))\b")
HEREDOC = re.compile(r"^([^\n]*)<<-?\s*['\"]?(\w+)['\"]?([^\n]*)\n(.*?)^\s*\2\b", re.S | re.M)
# 只打印或搜索的一段：里面的字不会被执行。带 $( 或反引号的、后面用管道喂给解释器的不算（可能真跑）
SAYS = re.compile(r"((?:^|[;&|(\n])\s*)(?:echo|printf|grep|rg|git)\s(?:'[^']*'|\"(?:\\.|[^\"\\$`]|\$(?!\())*\"|[^;&|\n'\"$`()]|\$(?!\())*"
                  r"(?=$|[;&\n)]|\|\||\|(?![^;&\n]{0,300}\b(?:node|bun|tsx|python[\d.]*|sh|bash|zsh|xargs)\b))")
ASSIGN = re.compile(r"(?:^|[\s;&|(])(\w+)=['\"]?([^\s'\";|&()$`]+)")
CD = re.compile(r"(?:^|[;&|(\n])\s*cd\s+['\"]?([^\s'\";|&()]+)")
LAUNCH = re.compile(r"\.launch(?:Server|PersistentContext|_server|_persistent_context)?\s*\(")
# 真加载了 Playwright 才算会启动；只在字符串里提到启动代码（比如批量改文件）的不算
LOADS_JS = re.compile(r"\{[^{}\n]*\bchromium\b[^{}\n]*\}\s*(?:=|from\b)|\b(?:const|let|var)\s+chromium\s*=|\b(?:require|import)\b[^\n;]{0,80}playwright")
LOADS_PY = re.compile(r"\b(?:sync|async)_playwright\b")
DAILY = re.compile(rf"\bchannel['\"]?\s*[:=]\s*['\"]chrome['\"]|{EXE}")
VISIBLE = re.compile(r"\bheadless['\"]?\s*[:=]\s*(?:false|False)\b")
MAX_SCRIPT = 1024 * 1024
MAX_COMMAND = 50_000  # 再长就不看了，免得拖慢；漏网的由守护清理


def _call(code, start):
    """从左括号起取到配对的右括号；配不上就取后面 2000 字。"""
    depth = 0
    for i in range(start, min(len(code), start + 2000)):
        depth += {"(": 1, ")": -1}.get(code[i], 0)
        if depth == 0:
            return code[start:i + 1]
    return code[start:start + 2000]


def bad_code(code, python):
    if not (LOADS_PY if python else LOADS_JS).search(code):
        return False
    calls = (_call(code, m.end() - 1) for m in LAUNCH.finditer(code))
    return any(DAILY.search(call) and not VISIBLE.search(call) for call in calls
               if not (python and call.startswith("({")))  # Python 里的 launch({ 是在写 JS 文本


def _runs(m):
    return not {"--check", "-c"} & set(m.group(1).split())  # node 的 -c 就是 --check，只查语法不跑


def _inline(command, runs):
    """命令正文里会被执行的代码：(代码, 是不是 Python)。"""
    for head, _, tail, body in HEREDOC.findall(command):
        line = head + " " + tail + " "
        if re.search(rf"{START}{PY}\s", line):
            yield body, True
        elif runs or re.search(rf"{START}{JS}\s(?!.*\s?(?:--check|-c)\s)", line):  # cat > x.cjs 再 node x.cjs：文件还没写出来，只能看这里
            yield body, False
            yield body, True
    rest = re.sub(r"\\(['\"])", r"\1", HEREDOC.sub(r"\1 \3", command))
    for pattern, python in ((INLINE_JS, False), (INLINE_PY, True)):
        if pattern.search(rest):
            yield rest, python


def _scripts(command, cwd):
    """命令直接跑的脚本文件：(内容, 是不是 Python)。相对路径从前面的 `cd` 算起，
    括号（子 shell）里的 cd 出了括号就作废。"""
    moves = {m.end(): m.group(1) for m in CD.finditer(command)}
    runs = {m.start(): m.group(2) for m in SCRIPT.finditer(command) if _runs(m)}
    folders = [cwd or "."]
    for i, ch in enumerate(command + " "):
        if i in moves:
            folders[-1] = os.path.join(folders[-1], os.path.expanduser(moves[i]))
        if i in runs:
            path = Path(folders[-1], os.path.expanduser(runs[i]))
            if path.is_file() and path.stat().st_size <= MAX_SCRIPT:
                yield path.read_text(encoding="utf-8", errors="replace"), path.suffix == ".py"
        if ch == "(":
            folders.append(folders[-1])
        elif ch == ")" and len(folders) > 1:
            folders.pop()


def blocked(command, cwd=""):
    if not command or len(command) > MAX_COMMAND or not ANY.search(command):
        return False
    names = dict(ASSIGN.findall(command))  # `S=/x; node $S/a.cjs` 按命令里的赋值展开
    command = re.sub(r"\$\{?(\w+)\}?", lambda m: names.get(m.group(1), m.group(0)), command)
    command = SAYS.sub(r"\1", command)
    if DIRECT.search(command):
        return True
    runs = any(_runs(m) for m in SCRIPT.finditer(command))
    return (any(bad_code(*found) for found in _inline(command, runs))
            or runs and any(bad_code(*found) for found in _scripts(command, cwd)))


def main():
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return
        if blocked((event.get("tool_input") or {}).get("command", ""), event.get("cwd") or ""):
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": REASON,
            }}, ensure_ascii=False))
    except Exception:
        return


if __name__ == "__main__":
    main()
