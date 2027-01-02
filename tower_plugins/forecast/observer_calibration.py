"""按本机历史轮长与会话清单完成比例算本轮进度；只读本地匿名统计，不碰被观察会话。"""
import functools
import json
import logging
import statistics
import threading

from tower_app import local_config

DEFAULT_LENGTHS = (9, 11, 13, 16, 20, 25, 30, 40, 48, 55, 65, 77, 92, 128, 159, 181, 204, 256, 389, 518)
MIN_SAMPLES = 30
MIN_LONGER = 3
MAX_LENGTH = 3600
RECENT = 400
CAP = 95
TODO_WEIGHT = 0.25  # 线上回测：清单占一半时偏差 20.8，占四分之一 17.1，不用清单 17.4
MARKS = (0.1, 0.3, 0.5, 0.7, 0.9)
SHAPES = tuple((power, half) for power in (0.4, 0.5, 0.6, 0.7, 0.8, 1)
               for half in (10, 15, 20, 30, 45, 60, 90, 120, 180, 300))
BUCKETS = ((60, '1分钟内'), (180, '1–3分钟'), (300, '3–5分钟'), (600, '5–10分钟'))
_LOCK = threading.Lock()
_CACHE = {}


def _sources():
    path = local_config.env_file().with_name('observer-metrics.jsonl')
    return path.with_suffix('.jsonl.1'), path


def lengths():
    """最近已结束轮次的秒数；样本不足用内置分布。"""
    sources = _sources()
    try:
        key = tuple((stat.st_mtime_ns, stat.st_size) if (stat := _stat(path)) else None for path in sources)
    except OSError:
        return DEFAULT_LENGTHS
    with _LOCK:
        if _CACHE.get('key') == key:
            return _CACHE['value']
    found = []
    for path in sources:
        if not path.exists():
            continue
        try:
            with path.open(encoding='utf-8', errors='replace') as stream:
                for line in stream:
                    if '"end"' not in line:
                        continue
                    try:
                        row = json.loads(line)
                        elapsed = row.get('elapsed')
                        if row.get('event') == 'end' and type(elapsed) is int and 0 < elapsed <= MAX_LENGTH:
                            found.append(elapsed)
                    except (ValueError, AttributeError):
                        continue
        except OSError as exc:
            logging.getLogger(__name__).warning('observer lengths read failed: %s; using defaults', type(exc).__name__)
            return DEFAULT_LENGTHS
    value = tuple(sorted(found[-RECENT:])) if len(found) >= MIN_SAMPLES else DEFAULT_LENGTHS
    with _LOCK:
        _CACHE.update(key=key, value=value)
    return value


def _stat(path):
    try:
        return path.stat()
    except FileNotFoundError:
        return None


@functools.lru_cache(maxsize=8)
def _peaks(history):
    """每个历史轮长刚被越过前的曲线值；越过后中位数会回落，取已到过的最高值保证只升不降。"""
    return tuple((length, statistics.median(100 * length / other for other in history if other >= length))
                 for length in sorted(set(history)))


def _smooth(elapsed, shape):
    power, half = shape
    return 100 * elapsed ** power / (elapsed ** power + half ** power)


@functools.lru_cache(maxsize=8)
def _shape(history):
    """挑一条一直上涨的曲线贴合历史轮长：短轮很多、长轮也不少时，中位数曲线会停住不动，靠它补上。"""
    points = [(mark * length, 100 * mark) for length in sorted(history)[::max(1, len(history) // 80)] for mark in MARKS]
    return min(SHAPES, key=lambda shape: sum(abs(_smooth(elapsed, shape) - target) for elapsed, target in points))


def estimate(elapsed, todo=None, history=None):
    """已用秒数 → (百分比, 预计时间段)；比历史里绝大多数轮次都久时只给封顶值，不估时。"""
    history = history or lengths()
    longer = [length for length in history if length > elapsed]
    if len(longer) < MIN_LONGER:
        percent, eta = CAP, ''
    else:
        percent = max([statistics.median(100 * elapsed / length for length in longer)]
                      + [peak for length, peak in _peaks(tuple(history)) if length <= elapsed])
        percent = (percent + _smooth(elapsed, _shape(tuple(history)))) / 2  # 线上回放：偏差 32 降到 26
        remaining = statistics.median(length - elapsed for length in longer)
        eta = next((name for limit, name in BUCKETS if remaining < limit), '10分钟以上')
    if todo and type(todo.get('done')) is int and type(todo.get('total')) is int and todo['total'] >= 2:
        ratio = 100 * min(max(todo['done'], 0), todo['total']) / todo['total']
        percent = (1 - TODO_WEIGHT) * percent + TODO_WEIGHT * ratio
    return max(0, min(CAP, round(percent))), eta


def slow_after(history=None):
    """本机历史里 90% 的轮次在这个秒数前结束；超过就算「比平常久」。"""
    history = history or lengths()
    return history[min(len(history) - 1, int(len(history) * 0.9))]
