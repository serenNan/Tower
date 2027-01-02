#!/usr/bin/env python3
"""任务台账 → markdown 表（2026-09-10 用户定：「问题是什么 / 解决了什么」四列表）。

省 token 的关键：文字存在台账里，不是每次让调度台从上下文重编。
调度台在任务有进展时 `tasks.py set <id> --problem "..." --solved "..."` 写一次，
之后每次列表零成本重放。

用法：
    python3 tower_app/features/coordination/ledger/task_table.py            # 未关闭 + 今天关掉的
    python3 tower_app/features/coordination/ledger/task_table.py --all      # 全部
    python3 tower_app/features/coordination/ledger/task_table.py --open     # 只未关闭
"""
import tower_app.features.coordination.ledger.task_id as ids
import argparse
import json
import os
from datetime import date
from pathlib import Path

TASKS = Path(os.environ.get("TOWER_TASKS_FILE")
             or Path(__file__).resolve().parents[3] / ".local/tasks.json")


def _rows(tasks, scope):
    today = date.today().isoformat()
    for t in tasks:
        closed = t.get("state") == "closed"
        if scope == "open" and closed:
            continue
        if scope == "today" and closed and not t.get("updated", "").startswith(today):
            continue
        yield t


def _state(t):
    """状态列：已关的标已关，其余用 awaiting 的有无区分等人还是在跑。"""
    if t.get("state") == "closed":
        return "✅ 已关"
    if t.get("state") == "awaiting":
        return "等你定" + (f"：{t['awaiting'][:20]}" if t.get("awaiting") else "")
    return "进行中"


def render(tasks, scope="today"):
    rows = sorted(_rows(tasks, scope),
                  key=lambda t: (t.get("state") != "closed", ids.sort_key(t["id"])))
    if not rows:
        return "台账里没有符合条件的任务。"
    out = ["| # | 问题是什么 | 解决了什么 | 状态 |", "|---|---|---|---|"]
    for t in rows:
        num = f"{t['id']}（已关）" if t.get("state") == "closed" else str(t["id"])
        prob = t.get("problem") or t.get("title") or ""
        solved = t.get("solved") or t.get("brief") or "—"
        out.append(f"| {num} | {prob} | {solved} | {_state(t)} |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--all", action="store_const", const="all", dest="scope")
    g.add_argument("--open", action="store_const", const="open", dest="scope")
    ap.set_defaults(scope="today")
    a = ap.parse_args()
    data = json.loads(TASKS.read_text(encoding="utf-8"))
    print(render(data if isinstance(data, list) else data.get("tasks", []), a.scope))


if __name__ == "__main__":
    main()
