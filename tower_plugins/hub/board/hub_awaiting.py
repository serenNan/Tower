#!/usr/bin/env python3
"""hub_awaiting.py — 汇总台账里 state=awaiting 的任务，按分块格式出 Telegram MarkdownV2 稿。
用法: python3 hub_awaiting.py [--file PATH]（默认 ~/Projects/Tower/.local/tasks.json）
一个任务一块，块间空一行；每页最多 4 块，且加下一块会让本页超 3500 字符也提前换页
（每页至少 1 块，单块超长不拆）。页间打印一行 "---"，每页各自带一份 CTA。
块首按 kind（code/decide/commit/defer）配 emoji 🔴/🟡/🟢/⚪，缺省或不认识按 decide 落 🟡。
过版式请配 `tg_lint.py --list` 校验（分块格式含多个粗体标题/不限数字团，跳过 bold/digits 规则）。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import json, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DEFAULT_FILE = Path.home() / "Projects" / "Tower" / ".local" / "tasks.json"
_MD2_SPECIAL = set(r"_*[]()~`>#+-=|{}.!")
CTA = "👉 回「编号 \\+ 字」，如「3 A」"
PAGE_MAX_BLOCKS = 4
PAGE_MAX_CHARS = 3500
KIND_EMOJI = {"code": "🔴", "decide": "🟡", "commit": "🟢", "defer": "⚪"}


def _sync():
    """读台账前先对账 herdr 实况;tasks.py 未就绪或调用失败静默跳过,不阻塞主功能。"""
    tasks_py = REPO / "tower_app" / "tasks.py"
    if not tasks_py.exists():
        return
    r = subprocess.run([sys.executable, str(tasks_py), "sync"], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"[hub_awaiting] sync 失败: {r.stderr.strip()}", file=sys.stderr)


def md2(text) -> str:
    """正文转义为 Telegram MarkdownV2 安全文本（同 tower_app/status.py 的 md2）。"""
    return "".join(("\\" + c if c in _MD2_SPECIAL else c) for c in str(text))


def render_block(t):
    emoji = KIND_EMOJI.get(t.get("kind", ""), KIND_EMOJI["decide"])
    lines = [f"{emoji} *\\#{t['id']} {md2(t.get('title', ''))}*"]
    brief, awaiting = t.get("brief", ""), t.get("awaiting", "")
    advice, ask = t.get("advice", ""), t.get("ask", "")
    if brief:
        lines.append(f"`在做` {md2(brief)}")
    if awaiting:
        lines.append(f"`等你定` {md2(awaiting)}")
    # ask 只存裸字，这里套「回「」」；已以「回」开头的(旧数据)不再重套壳，但照样转义
    ask_s = str(ask).strip()
    ask_r = md2(ask_s) if ask_s.startswith("回") else f"回「{md2(ask)}」"
    if advice and ask:
        lines.append(f"*建议 {md2(advice)} → {ask_r}*")
    elif advice:
        lines.append(f"*建议 {md2(advice)}*")
    elif ask:
        lines.append(f"*{ask_r}*")
    return "\n".join(lines)


def paginate(blocks):
    """按块数上限 + 字符预算贪心分页，每页至少留 1 块，单块超长不拆。"""
    pages, cur = [], []
    for b in blocks:
        cand = cur + [b]
        if cur and (len(cand) > PAGE_MAX_BLOCKS
                    or len("\n\n".join(cand) + "\n\n" + CTA) > PAGE_MAX_CHARS):
            pages.append(cur)
            cur = [b]
        else:
            cur = cand
    if cur:
        pages.append(cur)
    return pages


def render(awaiting):
    if not awaiting:
        return f"*没有等你的*\n\n{CTA}"
    pages = paginate([render_block(t) for t in awaiting])
    return "\n\n---\n\n".join("\n\n".join(p) + "\n\n" + CTA for p in pages)


def main(argv):
    from tower_app.features.web.core import mirror_features
    if not mirror_features.enabled("hub"):
        return 0
    _sync()
    path = DEFAULT_FILE
    if "--file" in argv:
        path = Path(argv[argv.index("--file") + 1])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取台账失败：{path} — {e}", file=sys.stderr)
        return 2
    awaiting = [t for t in data.get("tasks", []) if t.get("state") == "awaiting"]
    print(render(awaiting))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
