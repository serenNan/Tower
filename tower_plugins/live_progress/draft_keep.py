"""draft_keep.py — 写手兜底：上一版没做完的条目被模型（多半因为换了话题）整批删掉时，程序侧保留一小批，几轮没人提再放行。
证据：新现状/下一步里提到了这条（字面 2 字组重合）且现状写了「已…完成/通过」→ 放行；现状写着「已提交未合/待合」→ 不放行、不计轮数。"""
import re

KEEP_OPEN = 3      # 一轮最多替模型保留几条
HOLD_ROUNDS = 3    # 同一条连续被保留这么多轮、现状/下一步里始终没人提，就放行
MENTION = 0.4      # 条目的 2 字组有这么多出现在新现状+下一步里，算「提到了」
SIMILAR = 0.5      # 新清单里有条目与它 2 字组重合到这个比例，算「换了说法」，不重复保留
DONE = re.compile(r"已(?:改|做|修|写|补|加|打通|完成|通过|解决|提交|合并)|完成|做完|改完|修好|补好|打通|做好|写好|测过|测试(?:全)?(?:过|通过)")
UNMERGED = re.compile(r"未合|没合|待合|还没合|等你合")


def bigrams(s):
    s = re.sub(r"\W", "", str(s or ""))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def overlap(a, b):
    """a 的 2 字组有多少比例出现在 b 里。"""
    x = bigrams(a)
    return len(x & bigrams(b)) / len(x) if x else 0.0


def retain(items, prev, status, nxt, held, ok=lambda c: True):
    """-> (新清单, held)。held = {条目: 已连续保留轮数}，随面板文件落盘；没有就当空。"""
    held = held if isinstance(held, dict) else {}
    unmerged = bool(UNMERGED.search(status or ""))
    text, out, new_held = f"{status} {nxt}", list(items), {}
    for p in prev:
        c = p["content"]
        if p["status"] == "completed" or len(new_held) >= KEEP_OPEN or not ok(c):
            continue
        if any(c == t["content"] or max(overlap(c, t["content"]), overlap(t["content"], c)) >= SIMILAR for t in items):
            continue
        mentioned = overlap(c, text) >= MENTION
        if mentioned and DONE.search(status or "") and not unmerged:
            continue  # 现状明说做完了
        n = held.get(c, 0) if isinstance(held.get(c), int) else 0
        if not mentioned and n >= HOLD_ROUNDS and not unmerged:
            continue  # 连续几轮没人提，放行
        new_held[c] = n if mentioned else min(n + 1, HOLD_ROUNDS)
        out.append({**p, "status": "pending"} if p["status"] == "in_progress" and not p.get("owner") else dict(p))
    return out, {c: n for c, n in new_held.items() if n}
