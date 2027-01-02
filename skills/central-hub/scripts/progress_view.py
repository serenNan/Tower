#!/usr/bin/env python3
"""progress_view.py — 汇总一个或多个业务项目的 `.local/progress.json`（由各项目
Stop hook 写入，见 `progress_report.py`），关联 Tower 任务台账拿更权威的 title，
渲染成调度台一行一条的进度播报 + 「等你拍」清单。

用法：
    python3 progress_view.py                         # 默认读 TOWER_BIZ_REPO 指的业务项目
    python3 progress_view.py --project P1 --project P2

关联逻辑：调 `python3 -m tower_app.tasks list`（cwd=$TOWER_REPO，默认 Tower 主仓库，
调用时现读环境变量，不在 import 时算）按 progress.json 记录的 task_id 找台账任务，
title 为空时优先用台账的。task_id 为 null（关联不到任务）用 `#?` 占位。

state_source != "ledger"（脚本自己推断的）或本次台账读取失败，一律在行尾标
`(推断)`，让调度台一眼分清哪些是台账实锤、哪些是猜的。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
from tower_app.features.web.core import fail_log
from tower_app import local_config
import tower_app.features.coordination.ledger.task_id as ids
import argparse, json, os, subprocess, sys
from pathlib import Path

STATE_LABELS = {"running": "在跑", "awaiting": "等批", "blocked": "卡住",
                "done": "完成", "closed": "已关闭"}
TASKS_READ_FAIL_NOTE = "任务台账读取失败，展示的是原始记录"


def _tower_repo():
    """路径常量调用时现读环境变量，不在 import 时算（Tower CLAUDE.md 硬约束）。"""
    return os.environ.get("TOWER_REPO") or str(Path(__file__).resolve().parents[3]).split("/.claude/worktrees/")[0]


def fetch_tasks():
    """调台账 CLI 拿任务列表，索引成 {id: task}。台账里编号可能重复（closed 的号
    被复用），同号优先取未关闭的，跟 tasks.py._find 语义一致。失败返回 ({}, False)，
    绝不抛异常拖垮整个视图。"""
    try:
        out = subprocess.run(
            ["python3", "-m", "tower_app.tasks", "list"],
            cwd=_tower_repo(), capture_output=True, text=True, timeout=10,
        )
        if out.returncode != 0:
            return {}, False
        tasks = json.loads(out.stdout)
        if not isinstance(tasks, list):
            return {}, False
    except Exception:
        fail_log.note()
        return {}, False
    by_id = {}
    for t in tasks:
        tid = t.get("id")
        if tid is None or not ids.matches(t, tid):
            continue
        existing = by_id.get(tid)
        if existing is None or (existing.get("state") == "closed" and t.get("state") != "closed"):
            by_id[tid] = t
    return by_id, True


def read_progress(path):
    """读一个项目的 progress.json。返回 (sessions_dict, note)：成功时 note 为
    None；文件不存在/解析失败/格式不对时 sessions 为 None、note 是给用户看的
    一句提示，调用方跳过该项目继续处理其他项目，不崩溃。"""
    p = Path(path)
    if not p.exists():
        return None, f"{path} 暂无进度记录"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, f"{path} 解析失败: {e}"
    sessions = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(sessions, dict):
        return None, f"{path} 格式不对（缺 sessions 字段）"
    return sessions, None


def build_row(session, tasks_by_id, tasks_ok):
    """把一条 progress.json 记录 + 台账关联结果拼成渲染用的行数据。"""
    task_id = session.get("task_id")
    title = (session.get("title") or "").strip()
    ledger_task = tasks_by_id.get(task_id) if (tasks_ok and task_id is not None) else None
    if ledger_task and not title:
        title = (ledger_task.get("title") or "").strip()
    if not title:
        sid = session.get("session_id") or ""
        title = f"{sid[:8] or '未知会话'} 未关联任务"
    state_source = session.get("state_source") or "inferred"
    return {
        "task_id": task_id,
        "title": title,
        "state": session.get("state") or "",
        "awaiting": session.get("awaiting") or "",
        "inferred": (not tasks_ok) or state_source != "ledger",
    }


def state_label(state):
    return STATE_LABELS.get(state, state or "未知")


def _tag(row):
    return f"#{row['task_id']}" if row["task_id"] is not None else "#?"


def format_row(row):
    line = (f"{_tag(row)} {row['title']} — {state_label(row['state'])}，"
            f"AWAITING: {row['awaiting'] or '无'}")
    return line + " (推断)" if row["inferred"] else line


def format_waiting_row(row):
    line = f"{_tag(row)} {row['title']} — AWAITING: {row['awaiting'] or '无'}"
    return line + " (推断)" if row["inferred"] else line


def render(rows, notes=()):
    lines = [format_row(r) for r in rows]
    waiting = [r for r in rows if r["state"] == "awaiting"]
    if waiting:
        lines += ["", "等你拍："] + [format_waiting_row(r) for r in waiting]
    if notes:
        lines += [""] + list(notes)
    return "\n".join(lines)


def collect_rows(projects, tasks_by_id, tasks_ok):
    """跨多个项目读 progress.json，返回 (rows, notes)。单个项目读取失败只记一条
    note、跳过，不影响其他项目。"""
    rows, notes = [], []
    for path in projects:
        sessions, note = read_progress(path)
        if note:
            notes.append(note)
            continue
        rows += [build_row(s, tasks_by_id, tasks_ok) for s in sessions.values()]
    rows.sort(key=lambda r: (r["task_id"] is None,
                             ids.sort_key(r["task_id"]) if r["task_id"] is not None else (0, 0)))
    return rows, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", action="append", dest="projects",
                     help="progress.json 路径，可传多次；不传则用默认项目列表")
    args = ap.parse_args(argv)
    biz = local_config.folder("TOWER_BIZ_REPO")
    projects = args.projects or ([str(biz / ".local/progress.json")] if biz else [])

    tasks_by_id, tasks_ok = fetch_tasks()
    rows, notes = collect_rows(projects, tasks_by_id, tasks_ok)
    if not tasks_ok:
        notes.append(TASKS_READ_FAIL_NOTE)

    print(render(rows, notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
