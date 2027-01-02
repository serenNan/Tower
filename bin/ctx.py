#!/usr/bin/env python3
"""薄入口：转发到 tower_app.ctx，保住 `python3 ~/Projects/Tower/bin/ctx.py` 这条命令。"""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # 直接跑时把仓库根放进查找路径

# OpenCode 状态行链路里有模块按裸名 import skills/central-hub/scripts 下的 board_status 等（过渡期清单），入口负责把目录放进 sys.path
sys.path.append(sys.path[0] + "/skills/central-hub/scripts")

from tower_app.features.web.core import fail_log  # noqa: E402
from tower_app.ctx import main  # noqa: E402

if __name__ == "__main__":
    fail_log.watch()
    main()
