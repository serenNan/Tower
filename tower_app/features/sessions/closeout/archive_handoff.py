#!/usr/bin/env python3
"""将过期的 .local/handoff 顶层条目按月移入 _archive/YYYY-MM/（只搬不删，默认 dry-run）。"""
import argparse
import datetime
import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[4]))  # 仓库根：按文件路径直接跑时用
from tower_app import local_config

ARCHIVE_DIR = '_archive'
PROTECTED_NAMES = frozenset({ARCHIVE_DIR, '图', 'fix-html-spec', 'voice-front.md'})
LOG_MAX_BYTES = 2 * 1024 * 1024
_ACTIVE_ID_RE = re.compile(r'^(?:#([A-Za-z0-9]+)(?:[\s·\-_.]|$)|任务书-([A-Za-z0-9]+)-)')


def default_dirs():
    repo = Path(os.environ.get('TOWER_MAIN_REPO') or Path.home() / 'Projects/Tower')
    biz = local_config.folder('TOWER_BIZ_REPO')
    return [repo / '.local/handoff', *([biz / '.local/handoff'] if biz else [])]


def default_tasks_file():
    env = os.environ.get('TOWER_TASKS_FILE')
    if env:
        return Path(env)
    repo = Path(os.environ.get('TOWER_MAIN_REPO') or Path.home() / 'Projects/Tower')
    return repo / '.local/tasks.json'


def default_log_file():
    env = os.environ.get('TOWER_ARCHIVE_HANDOFF_LOG')
    if env:
        return Path(env)
    repo = Path(os.environ.get('TOWER_MAIN_REPO') or Path.home() / 'Projects/Tower')
    return repo / '.local/archive_handoff.log'


def active_task_ids(tasks_file):
    """读取未关闭台账会话 ID 集合；文件缺失返回空集，解析失败返回 None（保守跳过）。"""
    path = Path(tasks_file)
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    items = data.get('tasks', data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None
    return {str(t.get('id')) for t in items if isinstance(t, dict) and t.get('id') and t.get('state') != 'closed'}


def entry_mtime_and_bytes(path):
    """返回条目的最新 mtime 与估算字节数；子目录取内部最大 mtime，防误归档近期活跃目录。"""
    st = path.lstat()
    latest, total = st.st_mtime, st.st_size if path.is_file() else 0
    if path.is_dir() and not path.is_symlink():
        for root, _, files in os.walk(path):
            rst = Path(root).lstat()
            if rst.st_mtime > latest:
                latest = rst.st_mtime
            for name in files:
                try:
                    fst = (Path(root) / name).lstat()
                    total += fst.st_size
                    if fst.st_mtime > latest:
                        latest = fst.st_mtime
                except OSError:
                    continue
    return latest, total


def is_protected(name, active_ids):
    if name.startswith('.') or name in PROTECTED_NAMES:
        return True
    m = _ACTIVE_ID_RE.match(name)
    tid = (m.group(1) or m.group(2)) if m else None
    return bool(tid and active_ids and tid in active_ids)


def unique_dest(dest_dir, name):
    target = dest_dir / name
    if not target.exists():
        return target
    stem, suffix = (Path(name).stem, Path(name).suffix) if '.' in name else (name, '')
    stamp = datetime.datetime.now().strftime('%H%M%S')
    for i in range(100):
        cand = dest_dir / f'{stem}-{stamp}{f"-{i}" if i else ""}{suffix}'
        if not cand.exists():
            return cand
    raise RuntimeError(f'无法为 {name} 生成不冲突目标名')


def plan_directory(handoff_dir, cutoff_ts, active_ids):
    """扫描单个 handoff 顶层，返回 (candidates, skipped_count)。"""
    root = Path(handoff_dir)
    if not root.is_dir():
        return [], 0
    candidates, skipped = [], 0
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if is_protected(entry.name, active_ids):
            skipped += 1
            continue
        try:
            mtime, size = entry_mtime_and_bytes(entry)
        except OSError:
            skipped += 1
            continue
        if mtime >= cutoff_ts:
            skipped += 1
            continue
        ym = datetime.datetime.fromtimestamp(mtime).strftime('%Y-%m')
        candidates.append({'src': entry, 'dest_dir': root / ARCHIVE_DIR / ym, 'ym': ym, 'size': size})
    return candidates, skipped


def log_line(log_file, run_id, step, msg):
    path = Path(log_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size >= LOG_MAX_BYTES:
        rot = path.with_suffix(path.suffix + '.1')
        path.replace(rot)
    ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with path.open('a', encoding='utf-8') as f:
        f.write(f'{ts} run={run_id} step={step} {msg}\n')


def archive_dirs(dirs, days=30, apply=False, tasks_file=None, log_file=None, now_ts=None):
    run_id = uuid.uuid4().hex[:8]
    log_path = Path(log_file) if log_file else default_log_file()
    now = now_ts if now_ts is not None else datetime.datetime.now().timestamp()
    cutoff = now - days * 86400
    active_ids = active_task_ids(tasks_file or default_tasks_file())
    if active_ids is None:
        log_line(log_path, run_id, 'abort', 'reason=tasks_json_unreadable rc=2')
        raise RuntimeError('台账 tasks.json 解析失败，保守中止归档')

    mode = 'apply' if apply else 'dry-run'
    log_line(log_path, run_id, 'start', f'mode={mode} days={days} dirs={len(dirs)} active_ids={len(active_ids)}')
    summary = {'run_id': run_id, 'mode': mode, 'days': days, 'moved': 0, 'bytes': 0, 'skipped': 0, 'items': []}
    for d in dirs:
        cands, skipped = plan_directory(d, cutoff, active_ids)
        summary['skipped'] += skipped
        for item in cands:
            if apply:
                item['dest_dir'].mkdir(parents=True, exist_ok=True)
                dst = unique_dest(item['dest_dir'], item['src'].name)
                shutil.move(str(item['src']), str(dst))
            else:
                dst = item['dest_dir'] / item['src'].name
            summary['moved'] += 1
            summary['bytes'] += item['size']
            summary['items'].append((str(item['src']), str(dst), item['size']))
        log_line(log_path, run_id, 'dir', f'path={d} candidates={len(cands)} skipped={skipped}')
    log_line(log_path, run_id, 'done', f'moved={summary["moved"]} bytes={summary["bytes"]} skipped={summary["skipped"]} rc=0')
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description='按月归档过期 .local/handoff 条目到 _archive/YYYY-MM/（默认 dry-run）')
    p.add_argument('--days', type=int, default=30, help='超过多少天未修改则归档（默认 30）')
    p.add_argument('--dir', action='append', dest='dirs', help='指定 handoff 目录（可多次传入，默认 Tower 和 TOWER_BIZ_REPO 指的业务项目）')
    p.add_argument('--apply', action='store_true', help='实际移动文件（不传则只预览）')
    args = p.parse_args(argv)
    if args.days < 1:
        print('ERROR --days 必须 >= 1', file=sys.stderr)
        return 2
    dirs = [Path(x) for x in args.dirs] if args.dirs else default_dirs()
    try:
        res = archive_dirs(dirs, days=args.days, apply=args.apply)
    except Exception as ex:
        print(f'ERROR {ex}', file=sys.stderr)
        return 2
    mb = res['bytes'] / (1024 * 1024)
    print(f"[{res['mode']}] run={res['run_id']} days={res['days']} items={res['moved']} size={mb:.1f}MB skipped={res['skipped']}")
    for src, dst, _ in res['items'][:15]:
        print(f'  {src} -> {dst}')
    if len(res['items']) > 15:
        print(f'  ... 另有 {len(res["items"]) - 15} 项')
    return 0


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
