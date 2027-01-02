"""mirror_workbuddy_quota.py — WorkBuddy 额度：后台每 60 秒只读本机 Magpie 代理的额度接口，
不读凭据、不出外网、不写原始 payload 或原始错误。只暴露额度数值、单位、时间和固定枚举 reason。

接口（固定）：GET http://127.0.0.1:3425/v1/magpie/quotas，2s 超时，禁环境代理、禁重定向，
响应上限 1MiB，只认 2xx。window.used/remaining 是百分比（不用），积分余额 = limit - amount；
amount 只缺 key 时按 0（显式 null 视为坏数据），amount > limit 直接 parse_failed。
readAt 必填，asOf 可选；任一存在的时间在未来或已过旧阈值都拒绝，不做 min 遮蔽。
多账号或多 credits 窗口无法安全归并时给 ambiguous，不盲选、不加总。
对外 read_at/reset_at/expires_at 只给 ISO 字符串或 null，age 由内部 epoch 计算。
"""
import json, os, sys, threading, time, urllib.request

from tower_app.features.web.core import background, fail_log, safe_save
from tower_plugins.quota.mirror_workbuddy_parse import FUTURE, PROVIDERS, _epoch, _iso, _parse, _valid  # noqa: F401  旧名字仍从本模块取

URL = "http://127.0.0.1:3425/v1/magpie/quotas"
TIMEOUT = 2
EVERY = 60
STALE = 300
MAX_BYTES = 1 << 20
SOURCE = "workbuddy-proxy"
REASONS = ("ok", "unknown", "ambiguous", "parse_failed")

_lock = threading.Lock()
_started = False
_stop = None
_last = None  # 最近一次成功解析的条目（read_at_s = 内部 epoch）
_failed_reason = None  # 最近一次刷新失败原因；成功后清空


def _reset():
    """测试用：清空缓存与幂等标记。"""
    global _last, _failed_reason, _started, _mod_ok
    with _lock:
        _last, _failed_reason, _started, _mod_ok = None, None, False, 0.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _fetch():
    req = urllib.request.Request(URL, headers={"Accept": "application/json"})
    with _opener().open(req, timeout=TIMEOUT) as r:
        code = getattr(r, "status", 200)
        if not isinstance(code, int) or not 200 <= code < 300:
            return None
        raw = r.read(MAX_BYTES + 1)
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_BYTES:
        return None
    return json.loads(raw.decode("utf-8"))


def refresh(now=None):
    """显式抓一次；成功覆盖缓存，失败保留上次数据并标记失败。从不记录原始响应或错误文本。"""
    global _last, _failed_reason
    now = time.time() if now is None else now
    try:
        item = _parse(_fetch(), now)
        reason = None if isinstance(item, dict) else (item or "unknown")
    except Exception as e:
        item, reason = None, "unknown"
        sys.stderr.write(f"mirror_workbuddy_quota: refresh failed ({type(e).__name__})\n")
    with _lock:
        if isinstance(item, dict):
            _last, _failed_reason = item, None
            return True
        _failed_reason = reason or "unknown"
        return False


def _unknown(reason="unknown"):
    return {"value": "", "available": None, "age": 0.0, "stale": True, "source": SOURCE,
            "reason": reason, "remaining": None, "total": None, "used": None, "unit": "",
            "read_at": None, "reset_at": None, "expires_at": None, "expiring_credits": None,
            "accounts": []}


def current(now=None):
    """纯缓存，不发起任何 I/O。无数据或数据失效返回安全 unknown。"""
    now = time.time() if now is None else now
    with _lock:
        d = dict(_last) if isinstance(_last, dict) else None
        failed = _failed_reason
    if d is None:
        return _unknown(failed or "unknown")
    src = d["read_at_s"]
    age = now - src
    stale = bool(failed) or age > STALE or src > now + FUTURE
    return {"value": f"{d['remaining']:g} {d['unit']}", "available": not stale,
            "age": max(0.0, age), "stale": stale, "source": SOURCE,
            "reason": "unknown" if stale else "ok",
            "remaining": d["remaining"], "total": d["total"], "used": d["used"],
            "unit": d["unit"], "read_at": d["read_at"], "reset_at": d["reset_at"],
            "expires_at": d["expires_at"], "expiring_credits": d["expiring_credits"],
            "accounts": [dict(a) for a in d.get("accounts") or []]}


MODELS_URL = "http://127.0.0.1:3425/v1/models"
MODELS_EVERY = 300
_mod_ok = 0.0  # 上次成功落盘的时间；失败不推进，下轮重试


def _models_path():
    """调用时才解析环境变量：模块只 import 一次，钉死路径测试没法改。"""
    from pathlib import Path
    return Path(os.path.expanduser(os.environ.get("TOWER_MAGPIE_MODELS")
                                   or (os.environ.get("XDG_CACHE_HOME") or "~/.cache") + "/opencode/magpie-models.json"))


def _fetch_models():
    """本机 Magpie 声明的模型表；同上禁代理、禁重定向、有大小上限。"""
    req = urllib.request.Request(MODELS_URL, headers={"Accept": "application/json"})
    with _opener().open(req, timeout=TIMEOUT) as r:
        # urlopen 对 4xx/5xx 直接抛 HTTPError，能读到这里就是 2xx；
        # 真实 HTTPResponse 没有 .status，别拿 getattr(r,"status") 当判据。
        code = getattr(r, "status", None) or getattr(r, "getcode", lambda: 200)()
        if not isinstance(code, int) or not 200 <= code < 300:
            return None
        raw = r.read(MAX_BYTES + 1)
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_BYTES:
        return None
    return json.loads(raw.decode("utf-8"))


def _model_rows(data):
    """只留 id 是字符串且带正数 context_length 的行；一条都没有视为坏数据。"""
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    out = []
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"]:
            continue
        win = r.get("context_length")
        if not _valid(win) or win <= 0:
            continue
        levels = [x for x in r.get("reasoning_levels") or [] if isinstance(x, str)] if isinstance(r.get("reasoning_levels"), list) else []
        out.append({"id": r["id"], "display_name": r.get("display_name") if isinstance(r.get("display_name"), str) else "",
                    "context_length": int(win), "reasoning_levels": levels,
                    "supported_reasoning_levels": [{"effort": x} for x in levels]})
    return out or None


def refresh_models(now=None):
    """抓一次模型表落盘给 OpenCode 适配只读；解析失败或读取失败都保留旧文件，返回 False。"""
    global _mod_ok
    now = time.time() if now is None else now
    if _mod_ok and now - _mod_ok < MODELS_EVERY:
        return False
    try:
        rows = _model_rows(_fetch_models())
    except Exception:
        fail_log.note()
        rows = None
    if not rows:
        return False
    path = _models_path()
    try:
        safe_save.write(path, json.dumps({"fetched_at": int(now), "data": rows}, ensure_ascii=False))
    except OSError:
        fail_log.note()
        return False
    _mod_ok = now
    return True


def _round():
    try:
        refresh()
    finally:
        refresh_models()


def start():
    """幂等：起一个后台 daemon 刷新线程，不阻塞、不立即同步抓取。"""
    global _started, _stop
    with _lock:
        if _started:
            return
        _started = True
        ev = _stop = threading.Event()
    background.every(_round, EVERY, name="workbuddy-quota", stop_event=ev)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()
