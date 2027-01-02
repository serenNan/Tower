#!/usr/bin/env python3
"""人工停放并关窗：采证据 → 写台账 → 关窗口 → 回填关闭结果。四步缺一不可，任一步失败就停。

用法：park_close.py <id> --waiting-on 用户 --waiting-for "拍方案" [--next-step ...] [--apply]
默认只打印将要执行的步骤（不写台账、不关窗口），加 --apply 才真做。

为什么不串成一条命令：台账是唯一写入口（tasks.py），采证据要读会话记录（脚本侧），
关窗口要 herdr。三段各自失败要能分别报出来，且台账没写进去就绝不许关窗口。
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import tower_plugins.parking.park_proof as pp
from tower_app import tasks as ledger

TASKS_PY = Path(__file__).resolve().parents[2] / 'tower_app/tasks.py'


def task_of(tid, tasks_file=None):
    """台账里的那条任务 -> dict；读不到返回 None（不猜）。编号会复用，同号优先取没关的那条（与台账口径一致）。"""
    path = tasks_file or os.environ.get('TOWER_TASKS_FILE') or str(TASKS_PY.parents[1] / '.local/tasks.json')
    try:
        tasks = json.loads(Path(path).read_text(encoding='utf-8')).get('tasks') or []
        return ledger._find({'tasks': [t for t in tasks if isinstance(t, dict) and t.get('id')]}, tid)
    except (OSError, ValueError, AttributeError):
        return None


def _run(cmd, timeout=45):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(cmd, 1, '', str(exc) or type(exc).__name__)


def _tail(result, limit=200):
    return (result.stderr or result.stdout or '').strip()[-limit:]


def _identity(task, tid):
    """台账里的线 -> 关窗要用的身份；没有窗口就返回 (None, 原因)。

    台账可能是稀疏的（真实台账没有 cwd/terminal，session 常为空串），所以权威身份只能从
    herdr 实况取；台账只用来定位要关哪个 pane。
    """
    pane = str(task.get('pane') or '')
    if not pane:
        return None, f'#{tid} 没有在跑的窗口，无需关窗'
    return {'old_pane': pane}, ''


def _live(parked, herdr):
    """pane -> (权威身份, live 状态, 原因)；取不到就返回 ({}, '', 原因)，调用方必须放弃采集。"""
    pane = parked['old_pane']
    anchor, status, why = pp.live_anchor(pane, herdr)
    if why:
        return {}, '', f'取不到窗口 {pane} 里的会话身份（{why}），台账未改、窗口未关'
    return dict(parked, **anchor), status, ''


def _park(tid, parked, waiting_on, waiting_for, next_step, proof_path):
    """写台账（唯一写入口）-> (generation, 原因)。写不进去就不会关窗口。"""
    cmd = [sys.executable, str(TASKS_PY), 'park', str(tid), '--waiting-on', waiting_on,
           '--waiting-for', waiting_for, '--proof-file', proof_path,
           '--session', parked['session'], '--cwd', parked['cwd'], '--runtime', parked['runtime']]
    r = _run(cmd + (['--next-step', next_step] if next_step else []), timeout=60)
    if r.returncode:  # 台账没停成就不关窗口，否则这条线找不回来
        return '', '台账没写进去：' + _tail(r)
    try:
        return json.loads(r.stdout)['parked']['generation'], ''
    except (ValueError, KeyError, TypeError):
        return '', '台账回执里没有停放代次，不能确认关闭结果，窗口未关'


def _close(herdr, tid, pane, gen):
    """关窗口并回填结果 -> (ok, 说明)。关失败也回填，让台账知道这条线只能回原会话恢复。"""
    r = _run([herdr, 'pane', 'close', pane], timeout=30)
    if r.returncode:
        why = _tail(r) or 'pane close 失败'
        _run([sys.executable, str(TASKS_PY), 'park-confirm', str(tid), '--generation', gen,
              '--close-failed', why], timeout=30)
        return False, '窗口没关掉（已记关闭失败，这条线只能回原会话恢复）：' + why
    r = _run([sys.executable, str(TASKS_PY), 'park-confirm', str(tid), '--generation', gen,
              '--closed'], timeout=30)
    if r.returncode:
        return False, '窗口已关，但关闭结果没确认成功：' + _tail(r)
    return True, f'#{tid} 已停放并关窗（代次 {gen}）；看板「停放」页签可恢复'


def park_and_close(tid, waiting_on, waiting_for, next_step='', herdr=None, apply=False,
                   tasks_file=None, snap=None):
    """-> (ok, why)。演练（apply=False）只读，不写台账、不关窗口。"""
    herdr = herdr or os.environ.get('HERDR_BIN_PATH') or 'herdr'
    task = task_of(tid, tasks_file)
    if task is None:
        return False, f'台账里没有 #{tid}'
    parked, why = _identity(task, tid)
    if parked is None:
        return False, why
    if not apply:  # 演练必须先于任何写入和外调：采证据/写台账/关窗一件都不做
        return True, (f'（只演练）将执行：采证据 → tasks.py park #{tid} → '
                      f'herdr pane close {parked["old_pane"]} → park-confirm --closed')
    parked, status, why = _live(parked, herdr)
    if not parked:
        return False, why
    path, _ = pp.proof_file(parked, snap if snap is not None else pp.ph.git_snapshot(parked['cwd']),
                            status)
    try:
        gen, why = _park(tid, parked, waiting_on, waiting_for, next_step, path)
        if not gen:
            return False, why
        return _close(herdr, tid, parked['old_pane'], gen)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('id')
    p.add_argument('--waiting-on', choices=('客户', '用户', '其他'), default='用户')
    p.add_argument('--waiting-for', required=True)
    p.add_argument('--next-step', default='')
    p.add_argument('--herdr', default='')
    p.add_argument('--apply', action='store_true', help='真写台账并关窗口；不加只演练')
    args = p.parse_args(argv)
    ok, why = park_and_close(args.id, args.waiting_on, args.waiting_for, args.next_step,
                             herdr=args.herdr or None, apply=args.apply)
    print(('' if ok else '失败：') + why)
    return 0 if ok else 1


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
