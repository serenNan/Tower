#!/usr/bin/env python3
"""已停用：改用 skills/central-hub/scripts/park_start.py（--idle 同等的自动停放），代码保留不删。

原用法：auto_park.py [--hours 48] [--apply]（默认只报不停，加 --apply 才真停）。
不动：本窗口、聚焦中的窗口、在跑或等审批的、名字不带 # 的常驻台、取不到会话记录的。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import argparse
import json
import subprocess
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_docs_index as dix
import tower_plugins.parking.park_proof as pp
from tower_app.features.web.core.mirror_transcript import transcript_path

TASKS_PY = Path(__file__).resolve().parents[2] / 'tower_app/tasks.py'
QUIET = ('idle', 'done')


def load_tasks():
    """台账里的任务列表；读不到返回 None（跟「没有任务」分开）。"""
    try:
        return json.loads(dix.tasks_path().read_text(encoding='utf-8')).get('tasks', [])
    except (OSError, ValueError, AttributeError):
        return None


def last_active(pane):
    """会话记录文件的修改时间；取不到返回 None。"""
    session = pane.get('agent_session') or {}
    value = session.get('value')
    if not value:
        return None
    path = value if session.get('kind') == 'path' else transcript_path({'sid': value, 'agent': pane.get('agent')})
    try:
        return os.stat(path).st_mtime if path else None
    except OSError:
        return None


def candidates(panes, tasks, own_pane, hours):
    """-> [{task, pane, hours, others}]，停得最久的在前；others 是同一页签里别的窗口数。"""
    by_pane = {t.get('pane'): t for t in tasks or [] if isinstance(t, dict)
               and t.get('state') not in ('closed', 'parked') and t.get('pane')}
    now, out = time.time(), []
    for pane in panes:
        task = by_pane.get(pane.get('pane_id'))
        if (not task or pane['pane_id'] == own_pane or pane.get('focused') or pane.get('agent_status') not in QUIET
                or not str(pane.get('label') or '').startswith('#')):
            continue
        active = last_active(pane)
        if active is None or now - active < hours * 3600:
            continue
        others = sum(1 for p in panes if p.get('tab_id') == pane.get('tab_id') and p is not pane)
        out.append({'task': task, 'pane': pane, 'hours': int((now - active) // 3600), 'others': others})
    return sorted(out, key=lambda c: -c['hours'])


def _park(tid, pane, days):
    """停放一条线并关窗：先采证据入台账，再关窗，最后回填「确实关掉了」。-> (ok, 说明)"""
    parked = {'old_pane': pane['pane_id'], 'cwd': pane.get('cwd') or '',
              'runtime': pane.get('agent') or '',
              'session': (pane.get('agent_session') or {}).get('value') or ''}
    path, _ = pp.proof_file(parked, pp.ph.git_snapshot(parked['cwd']), pane.get('agent_status') or '')
    try:
        r = subprocess.run([sys.executable, str(TASKS_PY), 'park', str(tid), '--waiting-on', '用户',
                            '--waiting-for', f'{days} 天没动静，自动停放', '--remind-days', '0',
                            '--proof-file', path], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc) or type(exc).__name__
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if r.returncode:  # 台账没停成就不关窗口，否则这条线找不回来
        return False, (r.stderr.strip() or r.stdout.strip() or f'退出码 {r.returncode}')
    try:
        gen = json.loads(r.stdout)['parked']['generation']
    except (ValueError, KeyError, TypeError):
        return False, '台账回执里没有停放代次，窗口未关'
    error = _run([os.environ.get('HERDR_BIN_PATH', os.path.expanduser('~/.local/bin/herdr')),
                  'pane', 'close', pane['pane_id']])
    if error:
        _run([sys.executable, str(TASKS_PY), 'park-confirm', str(tid), '--generation', gen,
              '--close-failed', error])
        return True, f'已停放，窗口没关掉：{error}'
    error = _run([sys.executable, str(TASKS_PY), 'park-confirm', str(tid), '--generation', gen,
                  '--closed'])
    return True, '已停放并关窗' + (f'，关闭结果没确认：{error}' if error else '')


def _run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return str(exc) or type(exc).__name__
    return '' if p.returncode == 0 else (p.stderr.strip() or p.stdout.strip() or f'退出码 {p.returncode}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hours', type=int, default=48)
    parser.add_argument('--apply', action='store_true', help='真停放并关窗口')
    args = parser.parse_args(argv)
    herdr = os.environ.get('HERDR_BIN_PATH', os.path.expanduser('~/.local/bin/herdr'))
    stamp = time.strftime('%m-%d %H:%M', time.localtime(time.time()))
    try:
        listed = subprocess.run([herdr, 'pane', 'list'], capture_output=True, text=True, timeout=10)
        if listed.returncode:
            raise RuntimeError(listed.stderr.strip() or f'退出码 {listed.returncode}')
        panes = [p for p in json.loads(listed.stdout)['result']['panes'] if isinstance(p, dict) and p.get('pane_id')]
        tasks = load_tasks()
        if tasks is None:
            raise RuntimeError('台账读不到')
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f'{stamp} 自动停放没跑成：{exc}')
        return 2
    found, failed = candidates(panes, tasks, os.environ.get('HERDR_PANE_ID'), args.hours), False
    for c in found:
        tid, pane_id, days = c['task']['id'], c['pane']['pane_id'], c['hours'] // 24
        head = f'{stamp} #{tid} {c["task"].get("title") or ""} · {pane_id} · {days} 天没动'
        if c['others']:
            head += f' · 同页签另有 {c["others"]} 个窗口（不动）'
        if not args.apply:
            print(head)
            continue
        ok, why = _park(tid, c['pane'], days)
        print(f'{head} · ' + (why if ok else f'停放失败：{why}'))
        failed = failed or not ok or '没关掉' in why
    if not args.apply:
        print(f'{stamp} 共 {len(found)} 条超过 {args.hours} 小时没动（只报不停，加 --apply 才停放）')
    return int(failed)


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
