#!/usr/bin/env python3
"""薄入口：转发到 visitor_cli，供会话里的 Agent 查看分享访客开放的文件夹。"""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # 直接跑时把仓库根放进查找路径
try:
    from tower_plugins.share.visitor_cli import main
except ImportError:
    def main(argv=None):
        print("未安装分享插件，无法使用访客连接命令", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
