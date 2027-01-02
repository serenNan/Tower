"""语音设提醒：和待办页的提醒是同一份，到点由 Tower 通知，不碰苹果的提醒事项。"""
import datetime as dt
import time

from tower_app.features.web.core import mirror_plugins
from . import log

FAR_S = 300*86400      # 写了月日却排到快一年后：多半是这个日子已经过了


def said_at(at, now):
    """念给他听的时间：今天、明天直接说，再远报月日。"""
    when, days = dt.datetime.fromtimestamp(at), (dt.date.fromtimestamp(at)-dt.date.fromtimestamp(now)).days
    day = {0: '今天', 1: '明天'}.get(days) or f'{when.month}月{when.day}号'
    return f'{day}{when.hour}点'+(f'{when.minute:02d}分' if when.minute else '')


def _coming(now):
    rows = mirror_plugins.ask('remind.refresh', now, default=[], safe=True) or []
    return sorted((row for row in rows if row['at'] > now), key=lambda row: row['at'])


def _line(row, now):
    return f'{said_at(row["at"], now)}，{row["text"]}'


def add(when, note, now=None):
    now = time.time() if now is None else now
    note = ' '.join(note.split())
    if not 0 < len(note) <= 500:
        return dict(ok=False, spoken='要提醒你什么？')
    try:
        at = mirror_plugins.ask('remind.parse_time', when, now, default=None)
    except ValueError:
        return dict(ok=False, spoken='没弄清几点提醒，再说一遍时间')
    if at is None:
        return dict(ok=False, spoken='提醒功能还没打开')
    if at-now > FAR_S:
        return dict(ok=False, spoken='这个时间已经过了，要改到什么时候？')
    row = mirror_plugins.ask('remind.create', note, at, None, now, default=None)
    if not row:
        return dict(ok=False, spoken='提醒功能还没打开')
    log('语音设提醒 '+row['id'][:8], 0)
    return dict(ok=True, spoken=f'设好了，{said_at(at, now)}提醒你：{note}')


def listed(now=None):
    now = time.time() if now is None else now
    rows = _coming(now)
    return dict(ok=True, words=f'还没到点的提醒 {len(rows)} 条'+('：'+'；'.join(_line(row, now) for row in rows[:10]) if rows else ''))


def drop(part, now=None):
    """只取消对得上唯一一条的。"""
    now = time.time() if now is None else now
    part = ' '.join(part.split())
    hits = [row for row in _coming(now) if part and part in row['text']]
    if len(hits) != 1:
        return dict(ok=False, spoken='有几条都对得上，取消哪条？'+'；'.join(_line(row, now) for row in hits[:3]) if hits else '没找到这条提醒')
    if not mirror_plugins.ask('remind.apply', 'delete', hits[0]['id'], None, None, now, default=False):
        return dict(ok=False, spoken='没取消成，再说一遍试试')
    log('语音取消提醒 '+hits[0]['id'][:8], 0)
    return dict(ok=True, spoken='取消了：'+_line(hits[0], now))
