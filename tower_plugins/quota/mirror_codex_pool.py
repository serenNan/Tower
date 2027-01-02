"""mirror_codex_pool.py — 同事搭的 codex-pool（云端 Codex 号池网关）额度：每号周用量、重置时间、重置卡张数。

网关只绑云端本机回环口，取数走 `ssh <主机> docker exec <容器> node -e …`，在容器里现读自己的
CXP_API_KEYS 调 `GET /v1/pool`：密钥不出云端、本机不存。只读——不调 refresh / switch（切号会兑换重置卡）。
脚本在容器内就把字段裁成白名单，邮箱、账号 ID、令牌都不出云端。

后台线程每 10 分钟刷一次写缓存（<主仓库>/.local/codex-pool.json，TOWER_CODEX_POOL_FILE 可改）；
失败保留旧缓存，超过 STALE 标过期。TOWER_CODEX_POOL_SSH=off（环境变量或 .local/tower.env）关掉；主机/容器名可用环境变量改。
"""
import json
import os
import shlex
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from tower_app import local_config
from tower_app.features.web.core import background, fail_log, safe_save
import tower_app.features.web.core.log_rotate as log_rotate
from . import mirror_pool_forecast

EVERY = 10 * 60
FIRST_DELAY = 20
STALE = 3600
TIMEOUT = 25
_lock = threading.Lock()
_started = False
_stop = None

# 容器内运行：读本机网关、只留白名单字段。远端命令用 shlex.quote 拼，不靠手写引号。
_JS = (
    'const k=(process.env.CXP_API_KEYS||"").split(",")[0].trim();'
    'fetch("http://127.0.0.1:"+(process.env.CXP_PORT||8080)+"/v1/pool",{headers:{authorization:"Bearer "+k}})'
    '.then(r=>{if(!r.ok)throw new Error("HTTP "+r.status);return r.json()}).then(d=>{const u=a=>(a.usage||{});const w=a=>(u(a).primary||{});'
    'console.log(JSON.stringify({current:d.current,strategy:d.strategy,'
    'fallback:d.fallback?{name:d.fallback.name,requests:d.fallback.requests}:null,'
    'accounts:(d.accounts||[]).map(a=>({name:a.name,state:a.state,plan:a.plan,available:a.available,'
    'needsRelogin:a.needsRelogin,usedPercent:w(a).usedPercent,windowMinutes:w(a).windowMinutes,'
    'resetAt:w(a).resetAt,resetCredits:u(a).resetCredits,checkedAt:u(a).checkedAt}))}))})'
    '.catch(e=>{console.error(String(e));process.exit(1)})'
)


def _command():
    host = (local_config.get("TOWER_CODEX_POOL_SSH") or "").strip()
    if host.lower() in ("", "0", "off", "false"):
        return None
    box = (os.environ.get("TOWER_CODEX_POOL_CONTAINER") or "codex-pool").strip()
    return ["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host,
            f"docker exec {shlex.quote(box)} node -e {shlex.quote(_JS)}"]


def disabled():
    """没填 TOWER_CODEX_POOL_SSH，或写成 off（环境变量或 .local/tower.env）时返回 True。"""
    return _command() is None


def _cache():
    f = os.environ.get("TOWER_CODEX_POOL_FILE")
    return Path(f) if f else log_rotate.log_dir() / "codex-pool.json"


def _log(msg):
    """只记时间与结果（退出码、stderr 头 200 字），不记命令输出正文。"""
    try:
        path = log_rotate.log_dir() / "codex-pool.log"
        log_rotate.rotate(path, 256 * 1024)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def _ts(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def parse(text):
    """网关 JSON -> 白名单字段；格式不对返回 None。"""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    accts = d.get("accounts") if isinstance(d, dict) else None
    if not isinstance(accts, list) or not accts:   # 空号池当取数失败，不覆盖旧缓存
        return None
    rows = [{"name": str(a.get("name") or "?"), "state": a.get("state"), "plan": a.get("plan"),
             "available": a.get("available") is True, "relogin": a.get("needsRelogin") is True,
             "used": _num(a.get("usedPercent")), "reset_at": a.get("resetAt"),
             "credits": _num(a.get("resetCredits"))} for a in accts if isinstance(a, dict)]
    fb = d.get("fallback") if isinstance(d.get("fallback"), dict) else None
    return {"current": d.get("current"), "strategy": d.get("strategy"), "accounts": rows,
            "fallback": {"name": fb.get("name"), "requests": _num(fb.get("requests"))} if fb else None}


def refresh():
    """取一次写缓存；失败（ssh 不通、超时、解析不了）返回 False、保留旧缓存，不抛错。"""
    cmd = _command()
    if not cmd:
        return False
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        _log(f"fail {type(e).__name__}")
        return False
    data = parse(r.stdout) if r.returncode == 0 else None
    if data is None:
        _log(f"fail rc={r.returncode} stderr={(r.stderr or '').strip()[:200]!r}")
        return False
    path = _cache()
    previous = current() or {}
    mirror_pool_forecast.record(data, previous.get('data', {}), time.time())
    try:
        safe_save.write(path, json.dumps(data, ensure_ascii=False))
    except OSError:
        fail_log.note()
        return False
    return True


def current(now=None):
    """-> {"data", "age", "stale", "at"} 或停用时 {"disabled": True}；没有缓存或读坏了返回 None。"""
    if disabled():
        return {"disabled": True}
    now = time.time() if now is None else now
    path = _cache()
    try:
        mtime = path.stat().st_mtime
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        return None
    age = max(0.0, now - mtime)
    return {"data": data, "age": age, "stale": age > STALE, "at": mtime}


def card(cur, now):
    """额度页「Codex 号池」卡：每号周用量 + 状态，合计重置卡，副行写重置时间与在用号。"""
    import tower_plugins.quota.mirror_quota as q
    name = "Codex 号池"
    if isinstance(cur, dict) and cur.get("disabled"):
        return q._card(name, ['<span class="qv">已停用</span>'], "号池取数已停用", False)
    if not cur:
        return q._card(name, ['<span class="qv">—</span>'], "未读到号池状态", False)
    d = cur["data"]
    rows, credits, ats = [], 0, []
    for a in d["accounts"]:
        tag = "" if a.get("available") else " · " + ("需重新登录" if a.get("relogin") else "不可用")
        rows.append(q._pct(q._esc(a["name"]), a.get("used")).replace("</span>", f"{q._esc(tag)}</span>"))
        credits += a.get("credits") or 0
        if _ts(a.get("reset_at")) is not None:
            ats.append(_ts(a["reset_at"]))
    rows.append(f'<span class="qv">重置卡 {int(credits)} 张</span>')
    sub = []
    if ats:
        sub.append(f"周 {q._when(min(ats), now)} 起重置")
    if d.get("current"):
        sub.append(f"在用 {d['current']}")
    if cur["stale"] or cur["age"] > 2 * EVERY:
        sub.append(f"{q._ago(cur['age'])}的数")
    return q._card(name, rows, " · ".join(sub) or "—", cur["stale"])


def _round():
    if disabled():
        return
    cur = current()
    if cur is None or cur.get("disabled") or cur["age"] > EVERY - 30:
        refresh()


def start():
    """幂等：起后台 daemon 线程；关掉（TOWER_CODEX_POOL_SSH=off）时不起。"""
    global _started, _stop
    with _lock:
        if _started or _command() is None:
            return
        _started = True
        ev = _stop = threading.Event()
    # 等看板起来再取；短命进程（单测、单次渲染）不会真去 ssh
    background.every(_round, EVERY, first=FIRST_DELAY, name="codex-pool-quota", stop_event=ev)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()
