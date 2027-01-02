#!/usr/bin/env python3
"""stray_guard.py <标记文件> <原工作区> <回不去的原因> — 唤醒后没能回到原隔离工作区的会话专用的 PreToolUse hook。

唤醒时随 --settings 只挂在那一条会话上：它第一次要动手（改文件、跑命令）时拦一下，让它先回去；说过就放行，
免得用户本来就想换地方时卡死。只用标准库；任何异常静默放行（exit 0、无输出），不影响宿主。
"""
import json
import os
import sys
import time
from pathlib import Path

TOGETHER = 2  # 秒：同一批并排发出的几个动作一起拦，别只拦第一个


def reason(tree, lost):
    if (Path(tree) / ".git").exists():
        how = f"先用 EnterWorktree（path={tree}）回去，再接着做刚才这一步；进不去就先告诉用户。用户明确要你在当前目录做的，直接重试即可。"
    else:
        how = "那里已经进不去了：要改文件或提交的，先告诉用户、问清在哪里改；只是查看的，直接重试即可。"
    return f"Tower：你休眠前在隔离工作区 {tree} 里干活，这次唤醒没能自动带你回去（{lost}）。{how}"


def check(data, mark, tree, lost, now):
    """-> 拦下的理由；放行返回空。"""
    if not mark.exists():
        return ""
    here, home = os.path.realpath(data.get("cwd") or "/"), os.path.realpath(tree)
    if here == home or here.startswith(home + os.sep):
        mark.unlink(missing_ok=True)
        return ""
    told = mark.read_text(encoding="utf-8").strip()
    if told and now - float(told) > TOGETHER:
        mark.unlink(missing_ok=True)
        return ""
    if not told:
        mark.write_text(str(now), encoding="utf-8")
    return reason(tree, lost)


def main():
    try:
        mark, tree, lost = sys.argv[1:4]
        why = check(json.load(sys.stdin), Path(mark), tree, lost, time.time())
    except Exception:  # noqa: BLE001 任何异常都不能挡住干活
        return
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
