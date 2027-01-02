#!/usr/bin/env python3
"""薄入口：转发到 tower_app.status，保住 `python3 ~/Projects/Tower/bin/status.py [--brief]` 这条命令。"""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # 直接跑时把仓库根放进查找路径
from tower_app.features.web.core import fail_log  # noqa: E402
from tower_app.status import main  # noqa: E402

if __name__ == "__main__":
    fail_log.watch()
    main()
