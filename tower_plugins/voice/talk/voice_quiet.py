"""会话多久没动静、是不是报错停下了、在等哪个下级：只备资料，怎么说给用户听写在 rules/front.md。"""
import os
import time
from pathlib import Path

from tower_app.features.notify.reminders.mirror_stuck import stuck

QUIET_S = 600                                  # 在跑却这么久没有新记录，才算没动静：跑测试、等命令几分钟是常事
STEPS = (10, 20, 30, 60, 120, 180, 360, 720, 1440)      # 只报到这几档，免得每过一分钟都算有变化、又说一遍
FAILED, QUIET, ASKING, RUNNING, IDLE, ASLEEP = STATES = ('出错停了', '没动静', '等用户', '在跑', '停着', '休眠')      # 要紧的在前，报的时候也按这个顺序
_errors = {}                                   # 会话记录 -> (改动时间, 大小, 末尾是不是接口报错)：文件没变不重读


def _stamp(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0


def _failed(path):
    try:
        stat = os.stat(path)
    except OSError:
        return False
    key = stat.st_mtime_ns, stat.st_size
    if _errors.get(path, ())[:1] != (key,):
        if len(_errors) > 500:
            _errors.clear()
        _errors[path] = key, bool(stuck(path))
    return _errors[path][1]


def look(path, busy, now=None):
    """-> (没动静几分钟, 是不是报错停下)。没有会话记录的不猜，按 0 分钟：状态文件一轮结束才写，拿它算会把刚开工的说成停了很久。"""
    path = str(path or '')
    if not path.endswith('.jsonl') or not os.path.isfile(path):
        return 0, False
    if not busy:
        return 0, _failed(path)
    helpers = Path(path.removesuffix('.jsonl'))/'subagents'      # 它派的帮手在干活，也算有动静
    try:
        inner = [_stamp(one) for one in helpers.rglob('*.jsonl')]      # 工作流的帮手在更下一层
    except OSError:
        inner = []
    last = max([_stamp(path), *inner])
    idle = (now or time.time())-last if last else 0
    return (int(idle//60) if idle >= QUIET_S else 0), False


def span(minutes):
    """12 -> 「超过 10 分钟」。"""
    step = max(one for one in STEPS if one <= max(minutes, STEPS[0]))
    return f'超过 {step} 分钟' if step < 60 else f'超过 {step//60} 小时'


def ties(rows, parents, state, name):
    """上级在等哪个下级 -> {上级窗口: 一句话}。parents：下级窗口 -> 上级窗口。上级自己在等用户、出错的不写，那才是要紧的；下级已经停下的不写，窗口没关不等于还在等它。"""
    by = {row['pane_id']: row for row in rows if row.get('pane_id')}
    found = {}
    for child, parent in sorted(parents.items()):
        if child not in by or parent not in by or child == parent or state(by[parent]) in (ASKING, FAILED, ASLEEP):
            continue
        at = state(by[child])
        if at in (IDLE, ASLEEP):
            continue
        found.setdefault(parent, []).append((STATES.index(at), f'{name(by[child])}{dict(zip(STATES, ("出错停了，等不到", "一直没动静", "在等用户", "还在跑")))[at]}'))
    return {parent: '在等下级：'+'，'.join(words for _, words in sorted(some)) for parent, some in found.items()}
