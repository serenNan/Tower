"""同一批可用账号、同一重置周期内的等权消耗估算。"""
from datetime import datetime
import math


def timestamp(value):
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value if math.isfinite(value) else None
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def measured(used):
    return type(used) in (float, int) and 0 <= used <= 100


def eligible(row, now):
    reset = timestamp(row.get('reset_at'))
    return (row.get('available') is True and not row.get('relogin') and measured(row.get('used'))
            and (reset is None or reset > now))


def _values(data, now):
    rows = [row for row in data.get('accounts', []) if isinstance(row, dict) and eligible(row, now)]
    return sorted(rows, key=lambda row: str(row.get('name')))


def _identity(rows):
    return [[row.get('name'), row.get('plan'), row.get('reset_at')] for row in rows]


def record(data, previous, now):
    rows = _values(data, now)
    values = [row['used'] for row in rows]
    samples = previous.get('samples')
    if not isinstance(samples, list) or _identity(rows) != previous.get('sample_accounts'):
        samples = []
    try:
        if samples and (not 0 < now - samples[-1][0] <= 1800 or len(samples[-1][1]) != len(values)
                        or any(new < old for new, old in zip(values, samples[-1][1]))):
            samples = []
        kept = [point for point in samples[-144:] if now - point[0] <= 86400]
    except (TypeError, IndexError, KeyError):
        kept = []
    data['sample_accounts'] = _identity(rows)
    data['samples'] = kept + [[now, values]]


def _predict(cur, rows, now, reset):
    waiting = ('', '待积累至少 1 小时的连续读数')
    if cur.get('stale') or cur.get('age', 0) > 1200:
        return '读数已旧，暂停预判', ''
    if not rows or not reset or any(not timestamp(row.get('reset_at')) for row in rows):
        return '重置时间或额度不足，暂不预判', ''
    samples = cur['data'].get('samples')
    if not isinstance(samples, list) or len(samples) < 4 or _identity(rows) != cur['data'].get('sample_accounts'):
        return waiting
    try:
        start, initial = samples[0]
        end, latest = samples[-1]
        elapsed = end - start
        if (elapsed < 3600 or not 0 <= now - end <= 1200 or len(initial) != len(rows)
                or latest != [row['used'] for row in rows]):
            return waiting
        spent = sum(latest) - sum(initial)
        if spent <= 0:
            return '', '近期未测到消耗，暂不预判'
        empty = end + (100 * len(rows) - sum(latest)) * elapsed / spent
    except (TypeError, ValueError, IndexError):
        return '历史读数异常，暂不预判', ''
    basis = f'参考近 {elapsed / 3600:.1f} 小时消耗'
    if empty >= reset:
        return '预计可撑到首次重置', basis
    return f'预计提前 {(reset - empty) / 3600:.1f} 小时耗尽', basis


def summary(cur, now):
    data = (cur or {}).get('data') or {}
    rows = _values(data, now)
    count = len(rows)
    used = sum(row['used'] for row in rows) / count if count else None
    reset = min(filter(None, (timestamp(row.get('reset_at')) for row in rows)), default=None)
    balance = f'约剩 {round(count * (100 - used) / 100, 2):g} 个满号' if count else '暂无可合计额度'
    prediction, basis = _predict(cur or {}, rows, now, reset)
    return dict(count=count, total=len(data.get('accounts', [])), used=used, reset=reset,
                balance=balance, prediction=prediction, basis=basis)
