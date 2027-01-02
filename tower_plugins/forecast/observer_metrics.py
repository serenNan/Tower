"""只记录匿名轮次和数值；时间进度误差只统计明确需要本人介入的轮次。"""
import json
import logging
import os
import re
import threading
import time
from dataclasses import replace
from pathlib import Path

from tower_app import local_config
from tower_app.features.web.core import mirror_preview
from tower_plugins.forecast import observer_calibration
from tower_plugins.forecast.observer_estimate import CATEGORIES, RANGES, STAGES
from tower_plugins.forecast.observer_signals import read_tail, turn_token

LOCK = threading.Lock()
CATEGORY_NAMES = {name for name, _ in CATEGORIES} | {'自主执行', '需要本人决定或补充', '等待他人'}
LIMIT = 2 * 1024 * 1024


def finish(anchor, previous):
    try:
        path = previous.version[0]
        size = os.stat(path).st_size
        facts, _, offset = read_tail(path, size)
        if facts.ended and (facts.turn == previous.turn or
                            facts.turn is None and 0 < offset <= previous.version[2] <= size):
            record('end', anchor, replace(previous, asks_owner=facts.asks_owner, ops_total=facts.ops_total))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        logging.getLogger(__name__).warning('observer final read failed: %s; skipping event', type(exc).__name__)


AGENTS = ('claude', 'codex', 'agy', 'pi', 'opencode')


def record(event, anchor, sample, *, elapsed=None, agent=None):
    if mirror_preview.active() or not re.fullmatch('[0-9a-f]{20}', anchor):
        return
    row = dict(event=event, ts=time.time(), anchor=anchor, turn=turn_token(sample.turn),
               elapsed=elapsed if event == 'pred' else sample.evidence()['elapsed'], ops_total=sample.ops_total)
    valid = type(sample.percent) is int and 0 <= sample.percent < 100
    if event == 'pred' and valid:
        row.update(stage=sample.stage if sample.stage in STAGES else '', percent=sample.percent if valid else None,
                   eta=sample.eta if valid and sample.eta in RANGES else '')
        if type(elapsed) is int and elapsed >= 0:
            row['shown_percent'], row['shown_eta'] = observer_calibration.estimate(elapsed, sample.turn_todo())
        row.update(request=sample.request if sample.request in CATEGORY_NAMES else '其他',
                   agent=agent if agent in AGENTS else '')
        todo = sample.todo or {}
        if type(todo.get('done')) is int and type(todo.get('total')) is int:
            row.update(todo_done=todo['done'], todo_total=todo['total'])
    elif event == 'end':
        row.update(asks_owner=bool(sample.asks_owner))
    else:
        return
    path = local_config.env_file().with_name('observer-metrics.jsonl')
    line = (json.dumps(row, ensure_ascii=False) + '\n').encode()
    try:
        with LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size + len(line) > LIMIT:
                path.replace(path.with_suffix('.jsonl.1'))
            with path.open('ab') as stream:
                stream.write(line)
    except OSError as exc:
        logging.getLogger(__name__).warning('observer metrics append failed: %s; skipping event', type(exc).__name__)


def summary(path):
    """覆盖率按有预测的已结束轮次算；绝对误差单位为百分点。"""
    path = Path(path)
    ends, predictions = {}, {}
    for source in (path.with_suffix('.jsonl.1'), path):
        if not source.exists():
            continue
        with source.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    key = row['anchor'], row['turn']
                    if not key[1]:
                        continue
                    if row['event'] == 'end':
                        ends[key] = row
                    elif row['event'] == 'pred' and (type(row.get('shown_percent')) is int or type(row.get('percent')) is int):
                        predictions.setdefault(key, []).append(row)
                except (ValueError, TypeError, KeyError):
                    continue
    errors = {'0-10': 0, '10-25': 0, '>25': 0}
    for key, end in ends.items():
        duration = end.get('elapsed')
        if not end.get('asks_owner') or type(duration) is not int or duration <= 0:
            continue
        for pred in predictions.get(key, []):
            elapsed = pred.get('elapsed')
            shown = pred.get('shown_percent')
            if type(elapsed) is int and 0 <= elapsed <= duration:
                error = abs((shown if type(shown) is int else pred['percent']) - 100 * elapsed / duration)
                errors['0-10' if error <= 10 else '10-25' if error <= 25 else '>25'] += 1
    covered = len(ends.keys() & predictions.keys())
    return dict(turns=len(ends), covered=covered, coverage=covered / len(ends) if ends else 0, errors=errors)
