#!/usr/bin/env python3
"""tg_topic_ctx.py —— UserPromptSubmit hook：话题投递前缀已瘦身成裸
`[TG #<id>]`（见 tg_topic_route.py），沟通规则改由这里按需注入。

读 tg_topic_prompt.txt（路径可用 TOWER_TG_PROMPT_FILE 覆盖，调用时读，不在
import 时钉死）。文件用 `===NON_TG===` / `===GENERAL===` 分三段，按 prompt
形态选一段注入：

1. 开头是 `[TG #<数字>]` —— 子话题转发，注入第一段（`<id>` 占位替换成实际编号）
2. 带 telegram 渠道标签但无上述前缀 —— 话题群 General / 私聊直发，注入第三段。
   这类轮次 Stop hook 的话题推送**管不到**（它只推带前缀的子话题轮次），
   不自己调 reply 工具用户就在 TG 干等（2026-09-15 实测：连着三轮没回，
   用户来问"为啥不回我"）
3. 其余 —— 终端/pane 直说，注入第二段

渠道判据认 source 值含 "telegram" 子串，不写死整串：插件真实注入的是
`plugin:telegram:telegram` 而不是 `telegram`（同 tg_turn.py，别再踩一次）。
缺 `===GENERAL===` 段时第 2 种回落到第二段，老文件向后兼容；文件不含
`===NON_TG===` 时按更老的格式处理（后两段为空，不命中即不注入）。
文件缺失/对应段为空/任何异常一律静默 exit 0，不输出。

本文件不 import tower_app。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import json
import re
from pathlib import Path

DEFAULT_PROMPT_FILE = Path(__file__).resolve().parents[2] / "skills" / "central-hub" / "tg_topic_prompt.txt"
TG_PREFIX_RE = re.compile(r"^\[TG #([0-9]+|[A-Z]+)\]")
CHANNEL_SOURCE_RE = re.compile(r'<channel source="([^"]*)"')
NON_TG_MARKER = "===NON_TG==="
GENERAL_MARKER = "===GENERAL==="


def _prompt_file():
    return Path(os.environ.get("TOWER_TG_PROMPT_FILE") or DEFAULT_PROMPT_FILE)


def _has_tg_channel_tag(text):
    """插件真实注入的 source 是 plugin:telegram:telegram，不是裸 telegram。"""
    m = CHANNEL_SOURCE_RE.search(text or "")
    return bool(m and "telegram" in m.group(1))


def _emit(content):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": content}}, ensure_ascii=False))


def main():
    try:
        data = json.load(sys.stdin)
        prompt = data.get("prompt") or ""
        m = TG_PREFIX_RE.match(prompt)
        raw = _prompt_file().read_text(encoding="utf-8")
        tg_part, _, rest = raw.partition(NON_TG_MARKER)
        non_tg_part, _, general_part = rest.partition(GENERAL_MARKER)
        if m:
            content = tg_part.strip()
            if content:
                _emit(content.replace("<id>", m.group(1)))
            return
        if _has_tg_channel_tag(prompt):
            # General / 私聊直发：没有脚本会替它推，回落到 NON_TG 段等于叫模型别回
            content = general_part.strip() or non_tg_part.strip()
        else:
            content = non_tg_part.strip()
        if content:
            _emit(content)
    except Exception:
        pass


if __name__ == "__main__":
    main()
