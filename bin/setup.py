#!/usr/bin/env python3
"""薄入口：把本仓库的宿主集成（MCP + 提醒 hook + pi 扩展）装进本机已装的宿主。
用法见 tower_app/features/sessions/setup/setup_cli.py。"""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # 直接跑时把仓库根放进查找路径
from tower_app.features.sessions.setup import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
