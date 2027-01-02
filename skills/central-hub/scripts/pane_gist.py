#!/usr/bin/env python3
"""pane_gist.py <pane_id> —— 读 pane 只吐要点,别把整屏拉进调度台上下文。

起因 2026-09-09 实测:调度台(opus + 上下文 39%)一家占全部会话开销四成,
而 `herdr pane read` 一次几千字**永久**留在上下文里,之后每一轮都在为它重复付费。
这个脚本把一屏压成三行:模型/上下文/跑了多久 + recap + 最后几行正文。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import re, subprocess, sys

NOISE = ("⏵⏵", "◐", "⚡", "new task?", "✔ Update", "✻ ", "⎿ ", "(ctrl+", "❯")


def gist(pane, tail_bytes=1600):
    """跑 herdr 拿一屏,交给纯函数压。真调 herdr,所以单测只测 gist_text。"""
    out = subprocess.run(["herdr", "pane", "read", pane, "--source", "visible"],  # recent 会让 herdr 滚轮翻全屏会话
                         capture_output=True, text=True).stdout
    return gist_text(out, tail_bytes)


def gist_text(out, tail_bytes=1600):
    out = out[-tail_bytes:]
    model = re.search(r"\[([A-Za-z0-9. ]+)\]", out)
    ctx = re.search(r"◐\s+█*\s*(\d+)%", out)
    up = re.search(r"⏱️\s+([0-9hm ]+)", out)
    recap = re.search(r"※ recap:\s*(.+?)(?:\n\s*\n|$)", out, re.S)

    lines = []
    for ln in out.split("\n"):
        s = ln.strip()
        if not s or s.startswith(NOISE):
            continue
        if sum(c in "─═-—│▁_" for c in s) > len(s) / 2:      # 分隔线(含嵌在中间的标题)
            continue
        if re.match(r"^\[?(Opus|Sonnet|Fable)", s) or re.match(r"^[◯⏺]\s", s):
            continue
        lines.append(s)

    res = ["模型=%s 上下文=%s 跑了=%s" % (model.group(1) if model else "?",
                                          ctx.group(1) + "%" if ctx else "?",
                                          up.group(1).strip() if up else "?")]
    if recap:
        # recap 后面常跟 "(disable recaps…)" / "new task? /clear…" / 分隔线,一律切掉
        txt = re.split(r"\(disable recaps|new task\?|─{5}", recap.group(1))[0]
        res.append("recap: " + " ".join(txt.split())[:300])
    body = [b for b in lines if not b.startswith("※ recap")][-5:]
    if body:
        res.append("尾部: " + " / ".join(b[:110] for b in body)[:500])
    return "\n".join(res)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("用法: pane_gist.py <pane_id> [尾部字节数]")
    print(gist(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1600))
