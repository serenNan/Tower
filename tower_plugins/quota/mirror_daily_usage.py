"""mirror_daily_usage.py — 额度页「每天消耗」表的后台采集：每 2 小时跑一次
`bunx ccusage daily --json --by-agent --timezone Asia/Shanghai`，把 daily 与 totals 原样落到
.local/ccusage-daily.json（TOWER_CCUSAGE_DAILY 可覆盖）。请求路径只读缓存，绝不跑命令。
金额是 ccusage 按 token 折算的估算价（estimated），不是订阅实扣。"""
import json, math, os, subprocess, threading, time
from pathlib import Path
from tower_app.features.web.core import background, fail_log, safe_save

EVERY = 2 * 60 * 60
STALE = 3 * EVERY
_snap = {"data": None, "at": 0.0, "fail_at": 0.0}
_started = False
_stop = None
_lock = threading.Lock()


def _store():
    p = os.environ.get("TOWER_CCUSAGE_DAILY")
    if p:
        return Path(p)
    try:
        import tower_app.features.web.core.mirror_docs as mirror_docs
        return mirror_docs.main_repo() / ".local" / "ccusage-daily.json"
    except ImportError:
        return Path(__file__).resolve().parents[2] / ".local" / "ccusage-daily.json"


def _bunx():
    return Path.home() / ".bun/bin/bunx"


def _cmd():
    """默认口径：全量日期、全来源、本机时区；不加 --offline（缓存价与默认在线价不同）。"""
    return [str(_bunx()), "ccusage", "daily", "--json", "--by-agent", "--timezone", "Asia/Shanghai"]


def _num(v):
    """ccusage 的数值字段：排除 bool / None / 字符串 / NaN / inf，拿不到返回 None。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _valid(j):
    """daily 允许为空（真的没用过也算合法），totals 必须有可用的 totalCost；空 {} 或坏值不能覆盖好数据。"""
    if not isinstance(j, dict) or not isinstance(j.get("daily"), list):
        return False
    t = j.get("totals")
    return isinstance(t, dict) and _num(t.get("totalCost")) is not None


def refresh(now=None):
    """跑一次采集，成功就换缓存并落盘；任何失败只记 fail_at，保留上一份好数据。"""
    now = time.time() if now is None else now
    bunx = _bunx()
    if not bunx.exists():
        with _lock:
            _snap["fail_at"] = now      # 采不了也要留下失败时间，页面不能永远显示旧数据像正常
        return False
    try:
        r = subprocess.run(_cmd(), capture_output=True, text=True, timeout=120)
        j = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        j = None
    if not _valid(j):
        with _lock:
            _snap["fail_at"] = now
        return False
    data = {"daily": j["daily"], "totals": j["totals"]}
    with _lock:
        _snap["data"], _snap["at"], _snap["fail_at"] = data, now, 0.0
    _write(_store(), {"at": now, "data": data})
    return True


def _write(path, payload):
    try:
        safe_save.write(path, json.dumps(payload))
    except OSError:
        fail_log.note()  # 落盘失败不影响本次内存结果，下次仍能采到


def daily(now=None):
    """-> {data, at, age, stale, failed, fail_at} 或 None（从未采集成功）。只读缓存。"""
    now = time.time() if now is None else now
    with _lock:
        data, at, fail_at = _snap["data"], _snap["at"], _snap["fail_at"]
    if data is None:
        return None
    age = max(0.0, now - at)
    return {"data": data, "at": at, "age": age, "stale": age > STALE,
            "failed": bool(fail_at), "fail_at": fail_at}


def start():
    """进程启动调一次：先读上次落盘结果，再起后台线程（重复调用不重复起）。"""
    global _started, _stop
    with _lock:
        if _started:
            return
        _started = True
        ev = _stop = threading.Event()
    try:
        j = json.loads(_store().read_text())
        if _valid(j.get("data")):
            with _lock:
                _snap["data"], _snap["at"] = j["data"], float(j.get("at") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    background.every(refresh, EVERY, name="daily-usage", stop_event=ev)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()
