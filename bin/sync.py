#!/usr/bin/env python3
"""统一查看、提交与推送主仓库和可选嵌套私有仓库（.local/private）。

用法：
  python3 bin/sync.py status               看主仓与私有仓（如有）的改动和待推提交
  python3 bin/sync.py commit -m "<说明>"    把两仓里已暂存（git add 过）的改动一起提交
  python3 bin/sync.py push [--public]      私有仓过 gitleaks 后直接推；主仓默认只列待推清单，加 --public 才真推
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def _root():
    return Path(__file__).resolve().parents[1]


def _repos(root):
    items = [("主仓", root)]
    priv = root / ".local" / "private"
    if (priv / ".git").exists():
        items.append(("私有仓", priv))
    elif (root / ".git").is_file():
        print("提示：当前在 worktree 中，未包含主仓库的嵌套私有仓", file=sys.stderr)
    return items


def _run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def _ahead(repo):
    """返回 (待推提交列表, 错误原因)；无上游或 git 报错时返回 (None, reason)，不冒充「无待推」。"""
    up = _run(["git", "rev-parse", "--verify", "--quiet", "@{u}"], repo)
    if up.returncode != 0:
        return None, "当前分支未设置上游（@{u}），无法核对待推提交"
    r = _run(["git", "log", "--oneline", "@{u}..HEAD"], repo)
    if r.returncode != 0:
        return None, (r.stderr or r.stdout).strip() or "读取待推提交失败"
    return [line for line in r.stdout.splitlines() if line.strip()], None


def cmd_status(root):
    rc = 0
    for label, repo in _repos(root):
        st = _run(["git", "status", "--short"], repo).stdout.strip()
        ahead, err = _ahead(repo)
        print(f"=== {label} ({repo.name}) ===")
        print(st if st else "(工作区干净)")
        if err:
            print(f"待推提交: 读取失败（{err}）")
            rc = 1
        elif ahead:
            print(f"待推提交 ({len(ahead)}):")
            for line in ahead:
                print(f"  {line}")
        else:
            print("待推提交: 无")
    return rc


def cmd_commit(root, message):
    committed = 0
    for label, repo in _repos(root):
        staged = _run(["git", "diff", "--cached", "--name-only"], repo)
        if not staged.stdout.strip():
            continue
        r = _run(["git", "commit", "-m", message], repo)
        if r.returncode != 0:
            print(f"{label} 提交失败:\n{r.stderr or r.stdout}", file=sys.stderr)
            return r.returncode
        print(f"{label} 已提交: {r.stdout.strip().splitlines()[0]}")
        committed += 1
    if not committed:
        print("两仓均无已暂存改动（请先 git add 需要提交的文件）")
    return 0


def _push_private(repo):
    ahead, err = _ahead(repo)
    if err:
        print(f"私有仓推送中止：{err}", file=sys.stderr)
        return 1
    if not ahead:
        print("私有仓无待推提交")
        return 0
    if not shutil.which("gitleaks"):
        print("私有仓推送中止：本机未找到 gitleaks", file=sys.stderr)
        return 2
    scan = _run(
        ["gitleaks", "git", str(repo), "--log-opts=-m --full-history --no-renames @{u}..HEAD", "--no-banner", "--redact"],
        repo,
    )
    if scan.returncode != 0:
        print("私有仓 gitleaks 未通过，已中止推送", file=sys.stderr)
        return scan.returncode
    r = _run(["git", "push"], repo)
    if r.returncode != 0:
        print(f"私有仓推送失败:\n{r.stderr or r.stdout}", file=sys.stderr)
        return r.returncode
    print(f"私有仓已推送 {len(ahead)} 笔提交")
    return 0


def cmd_push(root, push_public):
    repos = dict(_repos(root))
    if "私有仓" in repos:
        rc = _push_private(repos["私有仓"])
        if rc != 0:
            return rc
    ahead, err = _ahead(repos["主仓"])
    if err:
        print(f"主仓推送中止：{err}", file=sys.stderr)
        return 1
    if not ahead:
        print("主仓无待推提交")
        return 0
    if not push_public:
        print(f"主仓有 {len(ahead)} 笔待推提交（默认不自动推公开仓，确认后加 --public）：")
        for line in ahead:
            print(f"  {line}")
        return 0
    r = _run(["git", "push"], repos["主仓"])
    if r.returncode != 0:
        print(f"主仓推送失败:\n{r.stderr or r.stdout}", file=sys.stderr)
        return r.returncode
    print(f"主仓已推送 {len(ahead)} 笔提交")
    return 0


def main(argv=None, root=None):
    parser = argparse.ArgumentParser(description="统一管理主仓与可选私有仓的查看、提交和推送")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="查看两仓改动与待推提交")
    c = sub.add_parser("commit", help="提交两仓里已暂存的改动")
    c.add_argument("-m", "--message", required=True, help="提交说明")
    p = sub.add_parser("push", help="推送私有仓；加 --public 时同时推主仓")
    p.add_argument("--public", action="store_true", help="显式确认推送主仓（公开仓）")
    args = parser.parse_args(argv)
    base = Path(root) if root else _root()
    if args.cmd == "status":
        return cmd_status(base)
    if args.cmd == "commit":
        return cmd_commit(base, args.message)
    return cmd_push(base, args.public)


if __name__ == "__main__":
    raise SystemExit(main())
