"""mirror_session_days.py — 额度页「消耗」标签的按天会话用量：每天一份 `ccusage session --since D --until D`。

为什么按天：一个会话常开好几天，`ccusage session` 给的是会话从开到现在的总数；按天拆开后，
「最新一天 / 近 7 天」只加范围内那几天各会话真实花的钱，不再把几天累计全算到最后活动那天。
文件：.local/session-usage-days/<YYYY-MM-DD>.json（TOWER_SESSION_DAYS 可覆盖），{"day", "at", "rows": [精简行]}。
过去的日子算一次就不再动；每轮只重算今天和昨天（跨零点补齐），缺的旧日子每轮回填 BACKFILL 天，回填完前 10 秒一轮。
只留 KEEP_DAYS 天。请求路径只读文件（按目录 mtime 缓存），绝不跑命令。日志 log_dir()/session-days.log。"""
import json, math, os, subprocess, threading, time, uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import tower_plugins.quota.mirror_session_usage as su
from tower_app.features.web.core import background, safe_save
import tower_app.features.web.core.log_rotate as log_rotate

EVERY = 30 * 60
BACKFILL = 6
TZ = "Asia/Shanghai"   # 与每天消耗表同口径
_cache = {"key": None, "rows": [], "at": 0.0}
_run_lock = threading.Lock()
_lock = threading.Lock()
_started = False
_stop = None


def _dir():
    p = os.environ.get("TOWER_SESSION_DAYS")
    return Path(p) if p else su._root() / ".local" / "session-usage-days"


def _log(run, step, msg):
    try:
        path = log_rotate.log_dir() / "session-days.log"
        log_rotate.rotate(path, 512 * 1024)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} run={run} step={step} {msg}\n")
    except OSError:
        pass


def _ccusage(day, run):
    """一天的会话行；失败返回 None（不写文件，下轮再试）。"""
    bunx = Path.home() / ".bun/bin/bunx"
    d = day.strftime("%Y%m%d")
    cmd = [str(bunx), "ccusage", "session", "--json", "--since", d, "--until", d, "--timezone", TZ]
    if not bunx.exists():
        _log(run, "ccusage", f"day={day} result=bunx 不存在")
        return None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        _log(run, "ccusage", f"day={day} error={type(e).__name__}: {str(e)[:150]}")
        return None
    if r.returncode != 0:
        _log(run, "ccusage", f"day={day} exit={r.returncode} stderr={(r.stderr or '')[:200]!r}")
        return None
    try:
        rows = json.loads(r.stdout).get("session")
    except (ValueError, AttributeError):
        rows = None
    if not isinstance(rows, list):
        _log(run, "ccusage", f"day={day} result=返回结构不对")
        return None
    return rows


def _samples(data, day):
    if not isinstance(data, dict) or data.get('day') != day or not isinstance(data.get('samples'), dict):
        return {}
    return {minute: pair for minute, pair in data['samples'].items()
            if minute.isascii() and minute.isdecimal() and len(minute) <= 4
            and int(minute) < 1440 and str(int(minute)) == minute
            and isinstance(pair, list) and len(pair) == 2 and type(pair[0]) is int and pair[0] > 0
            and (pair[1] is None or (type(pair[1]) in (int, float) and 0 < pair[1] < math.inf))}


def _minute(day, timestamp):
    cutoff = datetime.fromtimestamp(timestamp)
    return cutoff.hour * 60 + cutoff.minute if cutoff.date() == day else None


def _write(day, rows, now):
    keep = []
    for r in rows:
        try:
            s = su._slim(r)
        except (TypeError, ValueError, AttributeError):  # 一行坏数据只丢这一行
            continue
        if s:
            keep.append(s)
    path = _dir() / f"{day.isoformat()}.json"
    try:
        samples = _samples(json.loads(path.read_text()), day.isoformat())
    except (FileNotFoundError, ValueError):
        samples = {}
    minute = _minute(day, now)
    if minute is not None and keep:
        priced = [su.priced(entry) for entry in keep]
        totals = su.totals(priced)
        missing_price = totals['unpriced'] or any(
            model['u'] and sum(model['t']) for entry in priced for model in entry['m'])
        samples[str(minute)] = [sum(totals['t']), None if missing_price else totals['c']]
    payload = {'day': day.isoformat(), 'at': now, 'rows': keep, 'samples': samples}
    safe_save.write(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return len(keep)


def _have():
    try:
        return {p.stem for p in _dir().glob("*.json")}
    except OSError:
        return set()


def missing(now=None):
    """KEEP_DAYS 天内还没算过的日子（不含今天、昨天），新的在前。"""
    today = date.fromtimestamp(time.time() if now is None else now)
    have = _have()
    return [d for d in (today - timedelta(days=i) for i in range(2, su.KEEP_DAYS))
            if d.isoformat() not in have]


def refresh(now=None, backfill=BACKFILL, wait=True, recent=True):
    """重算今天、昨天，并回填至多 backfill 个缺的旧日子；今天算成功返回 True。wait=False 时有别的在跑就直接返回 False。"""
    if not _run_lock.acquire(blocking=wait):
        return False
    try:
        now = time.time() if now is None else now
        run, today, t0 = uuid.uuid4().hex[:6], date.fromtimestamp(now), time.time()
        todo = ([today, today - timedelta(days=1)] if recent else []) + missing(now)[:max(0, backfill)]
        ok_today, done = False, []
        for d in todo:
            rows = _ccusage(d, run)
            if rows is None:
                continue
            try:
                n = _write(d, rows, now)
            except OSError as e:
                _log(run, "write", f"day={d} error={e}")
                continue
            done.append(f"{d}:{n}")
            ok_today = ok_today or d == today
        _prune(today)
        _log(run, "refresh", f"days={','.join(done) or '-'} took={time.time() - t0:.1f}s")
        return ok_today
    finally:
        _run_lock.release()


def _prune(today):
    edge = (today - timedelta(days=su.KEEP_DAYS)).isoformat()
    try:
        for p in _dir().glob("*.json"):
            if p.stem < edge:
                p.unlink()
    except OSError:
        pass


def load():
    """-> (rows, at)：每行是一天里一个会话的用量，带 "day"（YYYY-MM-DD）；at 为最近一次写入时刻。按目录 mtime 缓存：
    落盘和清理都是换文件名（os.replace / unlink），目录 mtime 必变；不逐个 stat，几十次系统调用在看板忙时要多等近半秒。"""
    try:
        key = (str(_dir()), _dir().stat().st_mtime_ns)
        with _lock:
            if _cache["key"] == key:
                return _cache["rows"], _cache["at"]
        names = sorted(p.name for p in _dir().glob("*.json"))
    except OSError:
        return [], 0.0
    rows, at, history = [], 0.0, {}
    for name in names:
        try:
            j = json.loads((_dir() / name).read_text())
            day = str(j.get("day") or name[:-5])
            at = max(at, float(j.get("at") or 0))
            rows += [su.priced({**r, "day": day}) for r in j.get("rows") or [] if isinstance(r, dict)]
            history[day] = (float(j.get('at') or 0), _samples(j, day))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    with _lock:
        _cache.update(key=key, rows=rows, at=at, history=history)
    return rows, at


def comparable(rows, day):
    with _lock:
        if rows is not _cache['rows']:
            return None
        history = _cache.get('history', {})
    timestamp, samples = history.get(day.isoformat(), (0, {}))
    _, previous = history.get((day - timedelta(days=1)).isoformat(), (0, {}))
    if not samples or not previous:
        return None
    try:
        minute = _minute(day, timestamp)
    except (ValueError, OverflowError, OSError):
        return None
    if str(minute) not in samples:
        return None
    nearest = min(map(int, previous), key=lambda value: (abs(value - minute), value))
    if abs(nearest - minute) > min(15, minute / 10):
        return None
    return minute, nearest, samples[str(minute)], previous[str(nearest)]


_last = 0.0  # 今天/昨天上次重算的时刻


def _round():
    global _last
    recent = time.time() - _last >= EVERY   # 回填期间今天/昨天仍按 30 分钟一轮，不跟着 10 秒一轮重算
    try:
        refresh(recent=recent)
    finally:
        if recent:
            _last = time.time()


def start():
    global _started, _stop
    with _lock:
        if _started:
            return
        _started = True
        ev = _stop = threading.Event()
    # 进程刚起，先让看板跑稳；还有日子没回填就跑密一点
    background.every(_round, lambda: 10 if missing() else EVERY, first=60, name="session-days", stop_event=ev)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()
