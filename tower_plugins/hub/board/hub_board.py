#!/usr/bin/env python3
"""hub_board.py — 置顶会话看板：读台账里未关闭(state∈{running,awaiting})的任务，
按 id 升序逐行输出「#编号 标题」到 stdout，交给 tg_board.sh 发送/置顶。
用法: python3 hub_board.py（台账路径: $TOWER_TASKS_FILE 或 <仓库根>/.local/tasks.json）

先调一次 tasks.py sync 对账（失败/tasks.py 未就绪静默跳过，仅 stderr 提示一行，不阻断出板）。
tg_board.sh 以 parse_mode=MarkdownV2 发送，标题按 md2() 转义（含 `#` 本身），保证发得出去。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import tower_app.features.coordination.ledger.task_id as ids
from tower_plugins.hub.board import hub_awaiting
import json, os, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
# 转义规则与 hub_awaiting.py 同一份（同目录，取上游 hub_awaiting 的 md2，避免两处漂移）
md2 = hub_awaiting.md2


def _sync():
    """读台账前先对账 herdr 实况。tasks.py 未就绪/调用失败一律静默跳过，只 stderr 提示，
    不阻塞主功能——看板不因对账失败而发不出来。"""
    tasks_py = REPO / "tower_app" / "tasks.py"
    if not tasks_py.exists():
        return
    try:
        r = subprocess.run([sys.executable, str(tasks_py), "sync"], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"[hub_board] sync 失败: {r.stderr.strip()}", file=sys.stderr)
    except Exception as e:
        print(f"[hub_board] sync 调用异常: {e}", file=sys.stderr)


def render(tasks):
    """按 id 升序逐行「#编号 标题」；无会话时单行「当前无会话」。"""
    if not tasks:
        return "当前无会话"
    ordered = sorted(tasks, key=lambda t: ids.sort_key(t["id"]))
    return "\n".join(md2(f"#{t['id']} {t.get('title', '')}") for t in ordered)


def main(argv):
    from tower_app.features.web.core import mirror_features
    if not mirror_features.enabled("hub"):
        return 0
    _sync()
    path = Path(os.environ.get("TOWER_TASKS_FILE") or REPO / ".local" / "tasks.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取台账失败：{path} — {e}", file=sys.stderr)
        return 2
    tasks = [t for t in data.get("tasks", []) if t.get("state") in ("running", "awaiting")]
    print(render(tasks))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
