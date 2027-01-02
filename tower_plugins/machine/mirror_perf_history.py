"""整机内存的历史：每分钟往文件追加一行，留 7 天；打开面板时才读文件取点，平时不占内存。

一行 = [时刻, 挪到硬盘 MB, 被压缩 MB, 压力(1 正常/2 偏紧/4 吃紧), {分类: MB}, {应用: MB}]，前四项放最前，取点时不必解析整行。
"""
import json
import os
import threading
import time
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core import mirror_preview, safe_save
from tower_plugins.machine.mirror_perf_plan import LIST_MIN

M = 1024 ** 2
KEEP = 7 * 86400
RANGES = {'1h': (3600, 60, 300), '24h': (86400, 600, 3600), '7d': (KEEP, 3600, 10800)}  # 秒：时段、每个点代表多久、断多久就不连线
PARTS = (('系统', 'system'), ('会话', 'sessions'), ('应用', 'apps'), ('Tower', 'tower'))
APP_MIN, GREW_MIN, GREW_MAX = LIST_MIN // M, 200, 3  # MB、MB、条
EVERY = 55  # 秒
_last = _sorted = _pruned = 0  # 上次按时记整机、上次记分类、上次清理；前两个各计各的，补分类不能顶掉下一分钟的整机数字
error = None  # 最近一次没写进去的原因，写成功才清
_lock = threading.Lock()


def _path():
    return Path(os.environ.get('TOWER_PERF_HISTORY') or docs.main_repo() / '.local' / 'perf-history.jsonl')


def _row(data, now):
    plan, apps, parts = data['plan'], {}, {}
    totals = plan.get('totals') or {}
    # 刚启动还没归类、或新起的进程还没认出归属时不记分类，免得把会话的占用报成某个应用涨了；误差最多到上榜线的一半
    if totals.get('apps') and totals.get('system') and plan['unplaced'] < GREW_MIN * M / 2:
        parts = {name: round(totals[key] / M) for name, key in PARTS}
        apps = {name: round(memory / M) for name, memory in plan['by_app'].items() if memory >= LIST_MIN}
    return [int(now), round(data['swap']['used'] / M), round(data['memory']['compressed'] / M), data['pressure']['value'], parts, apps]


def _stamp(line):
    try:
        return int(line[1:line.index(',')])
    except ValueError:
        return None


def _lines(since, until=float('inf')):
    """时段内写完整的行；磁盘满时可能留下半行甚至半个汉字，跳过。"""
    try:
        with open(_path(), encoding='utf-8', errors='replace') as f:
            return [line for line in f if line.endswith('}]\n') and since <= (_stamp(line) or 0) <= until]
    except FileNotFoundError:
        return []


def _append(row):
    with open(_path(), 'ab+') as f:
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b'\n':  # 上次只写进半行，另起一行，别把这条也粘坏
                f.write(b'\n')
        f.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode() + b'\n')


def _prune(now):
    path = _path()
    if path.exists():
        safe_save.write(path, ''.join(_lines(now - KEEP)))


def record(data, now=None):
    """快档、慢档跑完各问一次。整机数字每分钟记一条；那时归属没认全，认全后再补一条带分类的。

    出任何错都只留在 error 里，抛出去会让整个采集停掉。
    """
    global _last, _sorted, _pruned, error
    if data['stale'] or mirror_preview.active() and not os.environ.get('TOWER_PERF_HISTORY'):  # 预览副本不跟正式服务写同一个文件
        return
    with _lock:
        now = time.time() if now is None else now
        try:
            row = _row(data, now)
            due = not 0 <= now - _last < EVERY  # 时钟往回拨过就照记
            if not due and (not row[4] or 0 <= now - _sorted < EVERY):
                return
            if not 0 <= now - _pruned <= 86400:
                _prune(now)
                _pruned = now
            _path().parent.mkdir(parents=True, exist_ok=True)
            _append(row)
            _last, _sorted, error = now if due else _last, now if row[4] else _sorted, None
        except (OSError, ValueError, TypeError, KeyError) as exc:
            error = f'history: {type(exc).__name__} {exc}'


def _grew(lines):
    """时段里第一次有分类的那一分钟跟现在比，涨得最多的几个；「应用」是合计，不跟单个应用重复说。"""
    first = next((row for row in map(_parse, lines) if row and row[4]), None)
    last = next((row for row in map(_parse, reversed(lines)) if row and row[4]), None)
    if not first or last[0] <= first[0]:
        return [], None, None
    old, new = ({**row[5], **{k: v for k, v in row[4].items() if k != '应用'}} for row in (first, last))
    # 起点没记的应用只知道当时不到 APP_MIN，按 APP_MIN 算，宁可少报
    diff = sorted(((name, size - old.get(name, APP_MIN)) for name, size in new.items()), key=lambda item: -item[1])
    return [list(item) for item in diff if item[1] >= GREW_MIN][:GREW_MAX], first[0], last[0]


def _parse(line):
    try:
        row = json.loads(line)
        return row if len(row) == 6 else None
    except ValueError:
        return None


def series(name, now=None):
    """给曲线取点：每格留最高的一次（尖峰不能被抹平），格内出现过吃紧就标上。"""
    now = int(time.time() if now is None else now)
    name = name if name in RANGES else '24h'
    span, step, gap = RANGES[name]
    start = now - span
    lines, cells, peak, last = _lines(start, now), {}, None, None
    for line in lines:
        head = line[1:].split(',', 4)
        try:
            at, swap, pressure = int(head[0]), int(head[1]), 1 if head[3] == 'null' else int(head[3])
        except (ValueError, IndexError):
            continue
        cell = cells.setdefault((at - start) // step, [at, swap, pressure])
        if swap > cell[1]:
            cell[:2] = at, swap
        cell[2] = max(cell[2], pressure)
        peak = [at, swap] if peak is None or swap > peak[1] else peak
        last = [at, swap]
    grew, since, until = _grew(lines)
    return {'range': name, 'start': start, 'end': now, 'gap': gap, 'first': _stamp(lines[0]) if lines else None,
            'points': [cells[key] for key in sorted(cells)], 'peak': peak, 'now': last, 'grew': grew, 'grew_since': since, 'grew_until': until}
