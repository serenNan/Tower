#!/usr/bin/env python3
"""关闭 cwd 已删除的空闲 Codex pane。

用法：close_idle_codex.py [--apply]（默认只预览，加 --apply 才关闭）。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import argparse
import json
import subprocess


def find_idle_codex(panes, own_pane):
    """筛出空闲且工作目录已不存在的 Codex，始终排除本 pane。"""
    return [p for p in panes
            if p.get("agent") == "codex"
            and p.get("agent_status") in ("idle", "done")
            and p.get("pane_id") != own_pane
            and p.get("cwd") and not os.path.isdir(p["cwd"])]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="实际关闭候选 pane")
    args = parser.parse_args(argv)
    herdr = os.environ.get("HERDR_BIN_PATH", os.path.expanduser("~/.local/bin/herdr"))
    try:
        result = subprocess.run([herdr, "pane", "list"],
                                capture_output=True, text=True, timeout=10)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or f"退出码 {result.returncode}")
        panes = json.loads(result.stdout)["result"]["panes"]
        if not isinstance(panes, list) or any(
                not isinstance(p, dict) or not isinstance(p.get("pane_id"), str)
                or not p["pane_id"] for p in panes):
            raise ValueError("pane 列表格式错误")
        candidates = find_idle_codex(panes, os.environ.get("HERDR_PANE_ID"))
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"pane list 失败：{exc}", file=sys.stderr)
        return 2
    if not candidates:
        print("没有可关的 Codex pane")
        return 0
    failed = False
    for pane in candidates:
        pane_id = pane["pane_id"]
        if not args.apply:
            print(f"{pane_id}\t{pane['agent_status']}\t{pane.get('label') or ''}\t{pane['cwd']}")
            continue
        try:
            result = subprocess.run([herdr, "pane", "close", pane_id],
                                    capture_output=True, text=True, timeout=10)
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or f"退出码 {result.returncode}")
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            print(f"{pane_id}\t关闭失败：{exc}", file=sys.stderr)
            failed = True
        else:
            print(f"{pane_id}\t已关闭")
    if not args.apply:
        print(f"共 {len(candidates)} 个（dry-run，加 --apply 才关）")
    return int(failed)


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
