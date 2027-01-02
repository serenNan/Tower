"""mirror_tree.py — EnterWorktree / ExitWorktree 的一行说明。终端里是「● Exiting worktree / ⎿ Kept worktree (branch …) / Returned to …」，
这里同样直接露出，不收进折叠的「调用 N 次」。"""
import re

Q = r"[“\"]([^”\"]+)[”\"]"
CREATED = re.compile(r"Created worktree at " + Q + r"(?: on branch " + Q + ")?")
PRESERVED = re.compile(r"preserved at " + Q + r"(?: on branch " + Q + ")?")
BACK = re.compile(r"back in " + Q)


def _text(t):
    o = t.get("out") or {}
    return "\n".join(o.get("head", []) + o.get("tail", []))


def describe(t):
    """工具 dict -> (动作, 对象, 补充说明)；还没有结果时补充说明为空。"""
    parts = t["arg"].split(None, 2)
    what = parts[1] if len(parts) > 1 else ""
    text = _text(t)
    first = text.split("\n", 1)[0].strip()
    if t["name"] == "EnterWorktree":
        m = CREATED.search(text)
        sub = f"新建分支 {m[2]} · 目录 {m[1]}" if m and m[2] else f"目录 {m[1]}" if m else first
        return "进入", f"worktree {what}".strip(), sub
    back = BACK.search(text)
    where = f"回到 {back[1]}" if back else ""
    if t["status"] == "err" or not text:
        return "退出", "worktree", first
    if what == "remove" or "emoved" in first:
        return "退出", "worktree", " · ".join(x for x in ("已删除", where) if x)
    kept = PRESERVED.search(text)
    return "退出", "worktree", " · ".join(x for x in ("保留", f"分支 {kept[2]}" if kept and kept[2] else "", where) if x)
