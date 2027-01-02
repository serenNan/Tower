"""mirror_magpie_accounts.py — 只读 Magpie 本机数据：账号清单总数/启用数、Codex 重置卡。

数据源两个，都只读、不写、不请求供应商、不触发额度刷新：
1. Magpie 账号清单 `<data>/logins.json`：`agent`/`user`/`on`/`lapsed`（internal/provider/logins.go:41-56）。
   `on` 是 `bool json:"on,omitempty"`，Go 零值 false，故字段缺省即未启用；文件缺失或非数组则整体未知（None），
   绝不用额度接口的行数顶替账号总数。
2. Codex 重置卡：只读 Magpie 已缓存的额度快照，先问本机网关 `?kept=1`（不触发供应商刷新，gateway.go:855-859），
   再退回 `<data>/quotas.json`。`resets` 字段来自 provider.ResetCredits（internal/provider/codex_resets.go:22-45）：
   缺字段=未知（None），count=0 才是 0 张，each[].until 已过的卡不计入可用。
任一异常都降级成 None，不抛给渲染层；本模块不输出账号原文以外的任何凭据。
"""
import json, math, os, threading, time, urllib.request
from pathlib import Path
from tower_app.features.web.core import fail_log

DOMESTIC = "plugin:workbuddy"       # 国内版（copilot.tencent.com）
INTL = "plugin:workbuddy-ai"        # 国际版
CODEX_AGENT = "codex"
WB_PROVIDERS = {"workbuddy": DOMESTIC, "workbuddy-ai": INTL}

KEPT_URL = "http://127.0.0.1:3425/v1/magpie/quotas?kept=1"
TIMEOUT = 2
MAX_BYTES = 4 << 20
TTL = 60
FUTURE = 60      # 允许的时钟超前
_backend = None  # (at, data)；进程内缓存，避免热路径反复解析大文件
_lock = threading.Lock()


def _reset():
    """测试用：清空缓存。"""
    global _backend
    with _lock:
        _backend = None


def data_dir():
    """调用时才读环境变量；默认 Magpie 本机 runtime/data。"""
    return Path(os.path.expanduser(os.environ.get("TOWER_MAGPIE_DATA")
                                   or "~/Library/Application Support/workbuddy-proxy/magpie-private/runtime/data"))


def _valid(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)


def _epoch(text):
    if not isinstance(text, str) or not text.strip():
        return None
    from datetime import datetime
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _read_json(path, limit=MAX_BYTES):
    """只读前 limit 字节；读不到/超限/非法 JSON 一律 None。"""
    try:
        with open(path, "rb") as f:
            raw = f.read(limit + 1)
        if len(raw) > limit:
            return None
        return json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _bucket(rows, agent):
    sub = [r for r in rows if isinstance(r, dict) and r.get("agent") == agent]
    return {"total": len(sub),
            "enabled": sum(1 for r in sub if r.get("on") is True),
            "lapsed": sum(1 for r in sub if isinstance(r.get("lapsed"), str) and r["lapsed"].strip())}


UNKNOWN = {"total": None, "enabled": None, "lapsed": None}


def _accounts(rows):
    """清单行 -> 计数结构；非数组给全 None（未知），不回落成 0，也不回落成额度行数。"""
    if not isinstance(rows, list):
        return {"total": None, "enabled": None,
                "domestic": dict(UNKNOWN), "intl": dict(UNKNOWN), "codex": dict(UNKNOWN)}
    dom, intl, codex = _bucket(rows, DOMESTIC), _bucket(rows, INTL), _bucket(rows, CODEX_AGENT)
    return {"total": dom["total"] + intl["total"], "enabled": dom["enabled"] + intl["enabled"],
            "domestic": dom, "intl": intl, "codex": codex}


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _kept_quotas():
    """本机网关的 kept 快照（不触发刷新）；失败返回 None。"""
    try:
        req = urllib.request.Request(KEPT_URL, headers={"Accept": "application/json"})
        with _opener().open(req, timeout=TIMEOUT) as r:
            code = getattr(r, "status", None) or getattr(r, "getcode", lambda: 200)()
            if not isinstance(code, int) or not 200 <= code < 300:
                return None
            raw = r.read(MAX_BYTES + 1)
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_BYTES:
            return None
        d = json.loads(raw.decode("utf-8"))
        rows = d.get("data") if isinstance(d, dict) else None
        return rows if isinstance(rows, list) else None
    except Exception:
        fail_log.note()
        return None


def _cached_quotas():
    """本地 quotas.json：{ "provider/user": {at, quota, spans} }。外层 at 是这次读数的时刻，
    行内没有 readAt 时用它，避免把陈年快照当成刚读到。"""
    d = _read_json(data_dir() / "quotas.json")
    if not isinstance(d, dict):
        return None
    rows = []
    for v in d.values():
        if not (isinstance(v, dict) and isinstance(v.get("quota"), dict)):
            continue
        row = dict(v["quota"])
        if not row.get("readAt") and v.get("at"):
            row["readAt"] = v["at"]
        rows.append(row)
    return rows or None


def _quota_rows():
    return _kept_quotas() or _cached_quotas()


def _blank(acct, read, read_at):
    return {"account": acct, "known": False, "count": None, "until": None, "available": None,
            "expired": None, "read_at": read_at, "read_at_ts": read}


def _reset_row(row, now):
    """单个 Codex 账号 -> {account, known, count, until, available, expired, read_at}；不做跨账号加总。"""
    acct = row.get("user") or ""
    read = _epoch(row.get("readAt")) or _epoch(row.get("at"))
    read_at = _iso(read)
    resets = row.get("resets")
    if row.get("error") or row.get("readDeferred") or not isinstance(resets, dict):
        return _blank(acct, read, read_at)
    count = resets.get("count")
    if not _valid(count) or count < 0:
        return _blank(acct, read, read_at)
    count = int(count)
    each = resets.get("each")
    until = resets.get("until")
    if count == 0:
        return {"account": acct, "known": True, "count": 0, "until": None,
                "available": 0, "expired": 0,
                "read_at": read_at, "read_at_ts": read}
    if isinstance(each, list) and each:
        ats = [_epoch(x.get("until")) if isinstance(x, dict) else None for x in each]
        live = sum(1 for t in ats if t is None or t > now)
        dead = sum(1 for t in ats if t is not None and t <= now)
        live_ats = sorted(t for t in ats if t is not None and t > now)
        soon = live_ats[0] if live_ats else None
        return {"account": acct, "known": True, "count": count, "until": _iso(soon),
                "available": live, "expired": dead, "read_at": read_at, "read_at_ts": read}
    # each 缺失：只能按整体 until 判可用性；until 也没有就是「张数已知、可用未知」
    t = _epoch(until)
    if t is None:
        return {"account": acct, "known": True, "count": count, "until": None,
                "available": None, "expired": None,
                "read_at": read_at, "read_at_ts": read}
    live = count if t > now else 0
    return {"account": acct, "known": True, "count": count, "until": _iso(t),
            "available": live, "expired": count - live, "read_at": read_at, "read_at_ts": read}


def _iso(ts):
    if not _valid(ts):
        return None
    from datetime import datetime, timezone
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return None


def _snapshot(now):
    """一次性读清单与额度缓存；任一侧失败给 None。"""
    rows = _quota_rows()
    codex = None
    if rows is not None:
        codex = [_reset_row(r, now) for r in rows
                 if isinstance(r, dict) and r.get("provider") == "codex"]
    return {"accounts": _accounts(_read_json(data_dir() / "logins.json")), "codex_resets": codex}


def backend(now=None):
    """-> {"accounts": {...}|None, "codex_resets": [...]|None}；TTL 秒内复用，异常降级 None。"""
    global _backend
    now = time.time() if now is None else now
    with _lock:
        if _backend and 0 <= now - _backend[0] < TTL:
            return _backend[1]
    try:
        data = _snapshot(now)
    except Exception:
        fail_log.note()
        data = {"accounts": None, "codex_resets": None}
    with _lock:
        _backend = (now, data)
    return data


def accounts(now=None):
    """WorkBuddy 账号总数/启用数（含国内国际分项、Codex 分项）；未知时各值为 None。"""
    return backend(now).get("accounts")


def codex_resets(now=None):
    """每个 Codex 账号的重置卡；读不到任何来源时 None。"""
    return backend(now).get("codex_resets")
