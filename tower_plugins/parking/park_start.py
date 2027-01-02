#!/usr/bin/env python3
"""总管用的批量停放入口（逻辑在 tower_app/features/sessions/parking/park_batch.py）。

    park_start.py 5 19 21          # 按台账编号预览
    park_start.py --idle 24        # 24 小时没动且不在跑的线
    park_start.py 5 19 --apply     # 真发起（默认只预览）
    park_start.py 5 --hub work --as 工作总管

默认只预览，每条打印「编号 标题 → 会停 / 不能停：原因」；资格不够的跳过不影响别的条。
走的是与网页「停放」按钮同一条流程（park_initiate），总管发起的停放由发起人自己确认。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/central-hub/scripts"))

import tower_plugins.parking.park_batch as park_batch


def main(argv=None):
    ap = argparse.ArgumentParser(description='批量停放任务线：默认只预览，加 --apply 才真发起。')
    ap.add_argument('numbers', nargs='*', help='台账编号（可写 2B 这种）')
    ap.add_argument('--idle', type=int, metavar='小时', default=None,
                    help='停放会话记录超过这么多小时没更新、且不在跑的线')
    ap.add_argument('--apply', action='store_true', help='真发起（默认只预览）')
    ap.add_argument('--unknown-ok', action='store_true', help='认不出后台命令的线也停（先问过用户）')
    ap.add_argument('--hub', choices=('work', 'personal'), default='', help='台账缺归属时用它')
    ap.add_argument('--as', dest='as_', metavar='会话', default='', help='发起人：总管会话名或会话 id（只停自己分类的线）')
    args = ap.parse_args(argv)
    if bool(args.numbers) == (args.idle is not None):
        print('要么给编号，要么给 --idle 小时数（二选一）', file=sys.stderr)
        return 2
    rows, why, boss = park_batch.rows(args.numbers, args.idle if args.idle is not None else 24,
                                     args.hub, args.as_, os.environ.get('HERDR_PANE_ID') or '')
    for row in rows:
        print(park_batch.line(row))
    if why:
        print(f'没跑成：{why}', file=sys.stderr)
        return 2
    if not args.apply:
        print(f'共 {len(rows)} 条（只预览，加 --apply 才发起）')
        return 0 if rows and all(r['ok'] for r in rows) else 1
    done = park_batch.apply(rows, args.hub, boss, args.unknown_ok)
    for row in done:
        print(park_batch.line(row))
    return 0 if all(r['ok'] and r.get('done') for r in done) else 1


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
