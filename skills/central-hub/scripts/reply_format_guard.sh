#!/bin/sh
# UserPromptSubmit hook：每轮注入回复格式硬规则。
# 真源是 AGENTS.md「沟通与格式规范」节里的 <!-- INJECT: ... --> 那一行——
# 只放可执行指令，不放解释和原话引用（那些给人看，每轮注入是纯浪费）。
# 找不到 INJECT 行就回退整节；再找不到就静默跳过，绝不阻断对话。
set -eu
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
python3 - "$REPO/AGENTS.md" <<'PY'
import json, re, sys
try:
    md = open(sys.argv[1], encoding="utf-8").read()
except OSError:
    sys.exit(0)
m = re.search(r"<!--\s*INJECT:\s*(.*?)\s*-->", md, re.S)
if not m:
    sec = re.search(r"^## 沟通与格式规范\n(.*?)(?=^## )", md, re.S | re.M)
    if not sec or not sec.group(1).strip():
        sys.exit(0)
    text = sec.group(1).strip()
else:
    text = m.group(1).strip()
print(json.dumps({"hookSpecificOutput": {
    "hookEventName": "UserPromptSubmit",
    "additionalContext": "【回复格式】" + text,
}}))
PY
