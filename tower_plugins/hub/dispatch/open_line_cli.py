#!/usr/bin/env python3
"""一键开线入口（逻辑在 tower_app/features/coordination/open_line.py）。

    open_line.py --hub personal --title "看板改版" --problem "目标/验收/范围" --brief-file /tmp/brief.md
    open_line.py --hub work --cat fix --company 示例公司 --title "…" --problem "…" --brief-file … --dry-run

kind/model/effort 默认取 dispatch_roles.py 该分类的组长配置；--dry-run 只打印每一步不执行。
成功输出 JSON（id/pane/tab/agent/session/任务书路径）；失败回滚新开的 pane 和台账，退出码非 0。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tower_plugins.hub.dispatch import dispatch_roles
from tower_plugins.hub.dispatch import open_line


def main(argv=None):
    return open_line.main(argv, roles_loader=dispatch_roles.load)


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
