"""mirror_usage.py — 额度页「账号额度和花费」一行。额度读 claude-hud 的缓存（TOWER_USAGE_CACHE，缺省
~/.claude/plugins/claude-hud/.usage-cache.json），花费靠后台线程每 2 小时跑一次 `bunx ccusage daily`（慢，约 24 秒，
不能进请求），结果存内存并落盘 TOWER_MIRROR_USAGE（缺省 .local/mirror-usage.json），重启先读这份。拿不到的项不显示。"""
import json, os, subprocess, threading, time
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import background, fail_log
import tower_app.features.web.core.mirror_docs as docs

STALE = 30 * 60
EVERY = 2 * 60 * 60
_cost = {}
_lock = threading.Lock()
_started = False
_stop = None


def _cache_path():
    return Path(os.environ.get("TOWER_USAGE_CACHE") or Path.home() / ".claude/plugins/claude-hud/.usage-cache.json")


def _store_path():
    return Path(os.environ.get("TOWER_MIRROR_USAGE") or docs.main_repo() / ".local" / "mirror-usage.json")


def quota(now=None):
    """-> {five, seven, five_at, seven_at, age(秒), stale} 或 None。data 缺字段用 lastGoodData。"""
    try:
        j = json.loads(_cache_path().read_text())
        d, g = j.get("data") or {}, j.get("lastGoodData") or {}
        pick = lambda k: d.get(k) if d.get(k) is not None else g.get(k)
        age = (now or time.time()) - float(j.get("timestamp") or 0) / 1000
        out = {"five": pick("fiveHour"), "seven": pick("sevenDay"), "five_at": pick("fiveHourResetAt"),
               "seven_at": pick("sevenDayResetAt"), "age": age, "stale": age > STALE}
        return out if out["five"] is not None or out["seven"] is not None else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _sum(daily, today):
    """ccusage daily 数组 -> {today, month, day}；日期键兼容 period / date。"""
    cost = lambda x: float(x.get("totalCost") or 0)
    return {"today": round(sum(cost(x) for x in daily if (x.get("period") or x.get("date")) == today), 2),
            "month": round(sum(cost(x) for x in daily), 2), "day": today}


def refresh(now=None):
    """跑一次 ccusage，成功就更新内存和落盘；任何失败保留上次结果。"""
    bunx = Path.home() / ".bun/bin/bunx"
    if not bunx.exists():
        return False
    t = datetime.fromtimestamp(now or time.time())
    try:
        r = subprocess.run([str(bunx), "ccusage", "daily", "--json", "--since", t.strftime("%Y%m01")],
                           capture_output=True, text=True, timeout=120)
        c = _sum(json.loads(r.stdout)["daily"], t.strftime("%Y-%m-%d"))
        _cost.clear()
        _cost.update(c)
        p = _store_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(c))
        return True
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        fail_log.note()
        return False


def start():
    """镜像进程启动时调一次：先读上次落盘的结果，再起后台线程。"""
    global _started, _stop
    with _lock:
        if _started:
            return
        _started = True
        ev = _stop = threading.Event()
    try:
        _cost.update(json.loads(_store_path().read_text()))
    except (OSError, ValueError):
        pass
    background.every(refresh, EVERY, name="usage", stop_event=ev)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()


def _when(iso, now):
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return t.strftime("%H:%M" if t.date() == now.date() else "%m-%d")


def _pct(label, p, at, now):
    if p is None:
        return ""
    cls = "r" if p >= 80 else "o" if p >= 50 else ""
    w = _when(at, now) if at else ""
    return f'{label} <b class="{cls}">已用 {p:g}%</b>' + (f"（{w} 重置）" if w else "")


def line(now=None):
    """-> 看板顶部一行 HTML，只显示本周额度已用多少；什么都没有就是空串。内容同时当长轮询 token 的一部分，数字变了页面就刷新。"""
    ts = now or time.time()
    nd = datetime.fromtimestamp(ts)
    parts, q = [], quota(ts)
    if q:
        parts += [s for s in (_pct("本周额度", q["seven"], q["seven_at"], nd),) if s]
        if q["stale"]:
            parts.append(f'<span class="old">{int(q["age"] // 60)} 分钟前的数</span>')
    if not parts:
        return ""
    return f'<div class="usg{" st" if q and q["stale"] else ""}">{" · ".join(parts)}</div>'
