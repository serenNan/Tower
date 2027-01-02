#!/usr/bin/env python3
"""render_plist.py — 把仓库里的 launchd plist 模板渲染成当前用户的版本。

模板里只有两个占位符：__HOME__（用户目录）、__REPO__（Tower 主仓库根；在 worktree 里自动截回主仓库）。
用法: render_plist.py <模板> [-o 输出文件] [--home 目录] [--repo 目录] [--bind 地址]...
--bind 只给看板用：模板里只有本机地址，每写一个就多开放一处（网卡名如 en0，或 tailscale）。
不写 -o 打印到 stdout。只渲染，不安装、不 launchctl；安装脚本（install_*_launchd.sh）调它再拷到 ~/Library/LaunchAgents/。
"""
import argparse
import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape


def default_repo():
    return str(Path(__file__).resolve().parents[3]).split("/.claude/worktrees/")[0]


def render(text, home, repo):
    # 占位符都在 <string> 文本里：路径里的 & < > 要做 XML 转义，否则 plist 不合法
    return text.replace("__REPO__", escape(repo.rstrip("/"))).replace("__HOME__", escape(home.rstrip("/")))


LOCAL_BIND = "        <string>--bind</string>\n        <string>127.0.0.1</string>\n"


def open_to(text, binds):
    """在只听本机的看板模板里加上另外要开放的地址。"""
    if binds and text.count(LOCAL_BIND) != 1:
        raise SystemExit("这个模板没有 --bind 127.0.0.1，不能加开放地址")
    return text.replace(LOCAL_BIND, "".join(LOCAL_BIND.replace("127.0.0.1", escape(b)) for b in binds) + LOCAL_BIND) if binds else text


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("template")
    p.add_argument("-o", "--output")
    p.add_argument("--home", default=os.path.expanduser("~"))
    p.add_argument("--repo", default=default_repo())
    p.add_argument("--bind", action="append", default=[])
    args = p.parse_args(argv)
    out = render(open_to(Path(args.template).read_text(encoding="utf-8"), args.bind), args.home, args.repo)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
