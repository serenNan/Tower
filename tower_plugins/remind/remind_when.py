"""提醒时间的写法：命令行和语音前台共用。"""
import datetime as dt
import re
import time

LIMIT = 366 * 86400


def _calendar_time(value, current):
    clock = re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    tomorrow = re.fullmatch(r"(?:tomorrow\s+|明早|明天)(\d{1,2})(?::(\d{2})|点)?", value)
    date = re.fullmatch(r"(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})", value)
    if clock or tomorrow:
        match = clock or tomorrow
        target = current.replace(hour=int(match[1]), minute=int(match[2] or 0), second=0, microsecond=0)
        if tomorrow or target <= current:
            target += dt.timedelta(days=1)
        return target.timestamp()
    if date:
        for year in (current.year, current.year + 1):
            try:
                target = dt.datetime(year, *map(int, date.groups()))
            except ValueError:
                continue
            if target > current:
                return target.timestamp()
    raise ValueError("时间格式无效；可用 30m、2h30m、17:30、明早9点、tomorrow 09:00 或 10-24 09:00")


def parse_time(value, now=None):
    """本地时间：已过时刻顺延次日，已过月日顺延次年，最多未来366天。"""
    now = time.time() if now is None else now
    value = value.strip()
    duration = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", value)
    try:
        if duration and value:
            at = now + int(duration[1] or 0) * 3600 + int(duration[2] or 0) * 60
        else:
            at = _calendar_time(value, dt.datetime.fromtimestamp(now))
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("提醒时间无效；可用 30m、2h30m、17:30、明早9点、tomorrow 09:00 或 10-24 09:00") from exc
    if not now < at <= now + LIMIT:
        raise ValueError("提醒时间须在未来 366 天内，时长须大于零")
    return at
