"""draft_replay.py — 回放评测台（开发工具，产物只写 $TMPDIR/tower-todo-ds）：
对一条 transcript 逐轮回放旁路写手，写每轮快照和给人看的汇总 md。
用法：python3 -m tower_app.features.sessions.todo.draft_replay <transcript.jsonl> --name 短名 [--turns 15] [--version v3] [--todo-file 会话自己写的清单.json]"""
import argparse
import json
import os
import sys
from pathlib import Path

from tower_plugins.live_progress import draft_digest as dd, draft_writer as dw
from tower_app.features.web.core import mirror_transcript as mt

MARK = {"pending": "○", "in_progress": "◐", "completed": "●"}


def out_root():
    return Path(os.environ.get("TMPDIR") or "/tmp") / "tower-todo-ds"


def render(p):
    rows = [f"  {MARK[t['status']]} {t['content']}" for t in p["todos"]] or ["  （空清单）"]
    return "\n".join(rows + [f"  现状：{p['status']}", f"  下一步：{p['next']}"])


def changes(old, new):
    """相邻两版的差异行：+ 新增 / - 删除 / ~ 状态变 / ≠ 现状或下一步变。"""
    o, n = {t["content"]: t["status"] for t in old["todos"]}, {t["content"]: t["status"] for t in new["todos"]}
    rows = [f"+ {c}" for c in n if c not in o] + [f"- {c}" for c in o if c not in n]
    rows += [f"~ {c}：{o[c]} → {n[c]}" for c in n if c in o and o[c] != n[c]]
    if [t["content"] for t in old["todos"] if t["content"] in n] != [t["content"] for t in new["todos"] if t["content"] in o]:
        rows.append("↕ 顺序变了")
    return rows + (["≠ 现状/下一步更新"] if (old["status"], old["next"]) != (new["status"], new["next"]) else [])


def final_items(snap):
    """某版回放快照目录的最后一份面板 -> 条目文字列表（拿来当任务面板内容）。"""
    files = sorted(Path(snap).glob("*.json"))
    items = [t["content"] for t in json.loads(files[-1].read_text(encoding="utf-8"))["panel"]["todos"]] if files else []
    return [c for c in items if dw.keep_item(c)] or None  # 决定/收尾类不算大事


def replay(path, k=15, version="v4", caller=dw.call, tasks=None, first_n=0):
    """-> [{"i","user","panel","meta","digest_len"}]，从空面板起逐轮写：默认最近 k 轮；first_n>0 则从第 1 轮起的前 first_n 轮（冷启动，文件需在读尾范围内）。
    tasks：任务面板里的大事清单（字符串列表，每轮都给）。"""
    lines, _ = mt._tail_lines(path, dd.TAIL_BYTES)
    turns, first = dd.parse_turns(lines), dd.first_request(path)
    prev, rows = dw.EMPTY, []
    span = range(min(first_n, len(turns))) if first_n else range(max(0, len(turns) - k), len(turns))
    for i in span:
        text = dd.build(turns, i, first)
        prev, meta = dw.write(text, prev, version, caller, tasks)
        rows.append({"i": i, "user": turns[i]["user"], "panel": prev, "meta": meta, "digest_len": len(text)})
    return rows


def summary(name, version, rows, todo_file=None):
    n = max(len(rows), 1)
    tin, tout, sec = (sum(r["meta"][k] for r in rows) for k in ("in", "out", "sec"))
    bad = sum(not r["meta"]["ok"] for r in rows)
    md = [f"# {name} · {version} 回放（{len(rows)} 轮）", "",
          f"- 平均每轮：输入 {tin // n} token / 输出 {tout // n} token / {sec / n:.1f} 秒；合计 {tin}/{tout} token、{sec:.0f} 秒",
          f"- 轮摘要平均 {sum(r['digest_len'] for r in rows) // n} 字；模型回复不合规 {bad} 轮（保留上一版）", ""]
    prev = dw.EMPTY
    for r in rows:
        md += [f"## 第 {r['i'] + 1} 轮 · 用户：{dd.cut(r['user'], 60)}", "```", render(r["panel"]), "```"]
        ch = changes(prev, r["panel"])
        md += [f"变化：{'；'.join(ch) if ch else '无'}" + ("" if r["meta"]["ok"] else f"（⚠ {r['meta']['err']}）"), ""]
        prev = r["panel"]
    if todo_file and Path(todo_file).exists():
        data = json.loads(Path(todo_file).read_text(encoding="utf-8"))
        md += ["## 附：该会话当时自己写的最终清单", "```"]
        md += [f"  {MARK.get(t.get('status'), '?')} {t.get('content')}" for t in data.get("todos", [])] + ["```"]
    return "\n".join(md) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("transcript")
    ap.add_argument("--name", required=True)
    ap.add_argument("--turns", type=int, default=15)
    ap.add_argument("--version", default="v4", help="提示词版本（draft_prompt_<版本>.txt）")
    ap.add_argument("--label", help="产物里的版本标签，默认同 --version（如 v4t = 带任务面板对照）")
    ap.add_argument("--first", type=int, default=0, help="冷启动：从第 1 轮起回放前 N 轮（覆盖 --turns）")
    ap.add_argument("--tasks-from", help="把 <名>-<这个标签> 快照的终态清单当任务面板大事清单喂进去，如 v3")
    ap.add_argument("--todo-file")
    a = ap.parse_args(argv)
    root, label = out_root(), a.label or a.version
    tasks = final_items(root / f"{a.name}-{a.tasks_from}") if a.tasks_from else None
    rows = replay(a.transcript, a.turns, a.version, tasks=tasks, first_n=a.first)
    a.version = label
    snap = root / f"{a.name}-{a.version}"
    snap.mkdir(parents=True, exist_ok=True)
    for r in rows:
        (snap / f"{r['i'] + 1:03d}.json").write_text(json.dumps(
            {"user": r["user"], "panel": r["panel"], "meta": {k: v for k, v in r["meta"].items() if k != "raw"}},
            ensure_ascii=False, indent=1), encoding="utf-8")
    md = root / f"{a.name}.{a.version}.md"
    md.write_text(summary(a.name, a.version, rows, a.todo_file), encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
