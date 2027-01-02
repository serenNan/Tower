"""mirror_line_cost.py — 每条线累计消费金额 + 当前组长会话启动时刻。

金额：后台线程每 30 分钟跑一次 `bunx ccusage session --json`（单次 5–8 秒，绝不进请求路径），
按 sid 匹配（Claude 的 period 就是 sid；Codex 的 period 是 rollout-<时间>-<uuid>，按尾部 uuid 对）后，
把一条线（key=「台账号@created」）登记过的全部会话求和，落 .local/line-cost.json（TOWER_LINE_COST 可覆盖）。
sid 只增不减：换代后旧组长的钱仍累计。pi 算不出钱，只记「未计价」。金额是 ccusage 的估算价，非订阅实扣。
启动时刻：读 transcript 头部第一条带 timestamp 的记录，按 (agent, sid) 缓存。
日志写 log_dir()/line-cost.log：每行带时间、运行号、步骤、结果；失败写命令退出码和 stderr 前几行。
"""
import json, math, os, re, subprocess, sys, threading, time, uuid
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import background, safe_save
import tower_app.features.web.core.log_rotate as log_rotate

EVERY = 30 * 60
FIRST_DELAY = 30  # 进程刚起先等一轮看板快照把成员 sid 登记进来再采
STALE = 4 * EVERY  # 缓存超过 2 小时没更新：金额不显示，不拿旧数冒充
KEEP = 60 * 86400  # 整条线 60 天没在看板出现就清出缓存
UNPRICED = ("pi",)  # ccusage 给不出价（pi 的 cost.total 恒 0）
HEAD = 256 * 1024
UUID_TAIL = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_lines = {}  # key -> {"sids": {sid: agent}, "seen": ts, "cost": float|None, "by_agent": {agent: usd}}
_meta = {"at": 0.0, "fail_at": 0.0}
_starts = {}  # (agent, sid) -> (启动时刻 | None, 查询时刻)
_started = False
_stop = None
_lock = threading.Lock()


def reset():
    global _started
    with _lock:
        _lines.clear(), _starts.clear()
        _meta.update(at=0.0, fail_at=0.0)
        _started = False


def _store():
    p = os.environ.get("TOWER_LINE_COST")
    return Path(p) if p else log_rotate.log_dir() / "line-cost.json"


def _log(run, step, msg):
    try:
        path = log_rotate.log_dir() / "line-cost.log"
        log_rotate.rotate(path, 512 * 1024)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} run={run} step={step} {msg}\n")
    except OSError:
        pass  # 日志写不进不能拖垮采集


def register(key, sid, agent, now=None):
    """把一条线的一个会话登记进来（看板每次快照都调，只是内存写）。"""
    if not (key and sid and agent):
        return
    now = time.time() if now is None else now
    with _lock:
        e = _lines.setdefault(key, {"sids": {}, "seen": now, "cost": None, "by_agent": {}})
        e["sids"][sid] = agent
        e["seen"] = now


def note(key, start, name):
    """记下这条线当前组长会话的启动时刻和名字，随下次落盘进缓存，供总管列「建议重启」（见 over）。"""
    with _lock:
        e = _lines.get(key)
        if e is not None:
            e["start"], e["name"] = start, name


def over(hours=24, now=None):
    """缓存里组长会话已启动满 hours 小时、且最近 1 小时内还在看板上出现的线 -> [(名字, 已启动秒, 金额|None)]，最老的在前。"""
    now = time.time() if now is None else now
    try:
        lines = json.loads(_store().read_text()).get("lines") or {}
    except (OSError, ValueError, AttributeError):
        return []
    out = [(e.get("name") or k, now - e["start"], _num(e.get("cost"))) for k, e in lines.items()
           if isinstance(e, dict) and _num(e.get("start")) and now - float(e.get("seen") or 0) <= 3600
           and now - e["start"] >= hours * 3600]
    return sorted(out, key=lambda x: -x[1])


def info(key, now=None):
    """只读内存：{cost, by_agent, unpriced, at}；缓存没有或超过 STALE，cost 为 None。"""
    now = time.time() if now is None else now
    with _lock:
        e, at = _lines.get(key), _meta["at"]
        if not e:
            return {"cost": None, "by_agent": {}, "unpriced": [], "at": at}
        unpriced = sorted({a for a in e["sids"].values() if a in UNPRICED})
        fresh = e["cost"] is not None and at and now - at <= STALE
        return {"cost": e["cost"] if fresh else None, "by_agent": dict(e["by_agent"]) if fresh else {},
                "unpriced": unpriced, "at": at}


def cached(key, now=None):
    """只读盘上缓存（台账页、tasks.py list 用，不跑 ccusage）：{cost, by_agent, unpriced, at, start, age}；
    线不在缓存或超过 1 小时没在看板出现返回 None；金额超过 STALE 没更新则 cost 为 None，启动时长照给。"""
    now = time.time() if now is None else now
    try:
        j = json.loads(_store().read_text())
        e = (j.get("lines") or {}).get(key)
        at = float(j.get("at") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if not isinstance(e, dict) or now - float(e.get("seen") or 0) > 3600:
        return None
    start, cost = _num(e.get("start")), _num(e.get("cost"))
    fresh = cost is not None and at and now - at <= STALE
    return {"cost": cost if fresh else None, "by_agent": dict(e.get("by_agent") or {}) if fresh else {},
            "unpriced": sorted({a for a in (e.get("sids") or {}).values() if a in UNPRICED}), "at": at,
            "start": start, "age": max(0.0, now - start) if start else None}


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _index(rows):
    """ccusage session 行 -> {sid: [(agent, usd)]}；Codex 同一 sid 的多段 rollout 累加。"""
    idx = {}
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("period"), str):
            continue
        cost = _num(r.get("totalCost"))
        if cost is None:
            continue
        period, m = r["period"], UUID_TAIL.search(r["period"])
        for sid in {period, m.group(0)} if m else {period}:
            idx.setdefault(sid, []).append((r.get("agent") or "", cost))
    return idx


def _apply(idx, now):
    with _lock:
        for k in [k for k, e in _lines.items() if now - e["seen"] > KEEP]:
            del _lines[k]
        for e in _lines.values():
            by = {}
            for sid in e["sids"]:
                for agent, c in idx.get(sid, ()):
                    if agent not in UNPRICED:
                        by[agent] = by.get(agent, 0.0) + c
            e["by_agent"] = {a: round(c, 4) for a, c in by.items()}
            e["cost"] = round(sum(by.values()), 4)
        _meta["at"], _meta["fail_at"] = now, 0.0
        return {"at": now, "lines": {k: {**e, "sids": dict(e["sids"]), "by_agent": dict(e["by_agent"])} for k, e in _lines.items()}}


_run_lock = threading.Lock()  # 「立即刷新」与后台线程互斥，不同时跑两个 ccusage


def refresh(now=None, wait=True):
    """跑一次 ccusage 并换缓存、落盘；任何失败只记 fail_at 和日志，保留上一份好数据。与其他 refresh 串行；
    wait=False（「立即刷新」按钮）时后台正在跑就不排队，直接返回 False。"""
    if not _run_lock.acquire(blocking=wait):
        return False
    try:
        return _refresh(now)
    finally:
        _run_lock.release()


def _refresh(now=None):
    now = time.time() if now is None else now
    run, bunx = uuid.uuid4().hex[:6], Path.home() / ".bun/bin/bunx"
    cmd = [str(bunx), "ccusage", "session", "--json"]  # 不加 --offline：与额度页 daily 同价口径
    j, t0 = None, time.time()
    if not bunx.exists():
        _log(run, "ccusage", f"cmd={cmd[0]} result=bunx 不存在")
    else:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                _log(run, "ccusage", f"cmd={' '.join(cmd[1:])} exit={r.returncode} stderr={(r.stderr or '')[:200]!r}")
            else:
                j = json.loads(r.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            _log(run, "ccusage", f"cmd={' '.join(cmd[1:])} error={type(e).__name__}: {str(e)[:150]}")
    if not (isinstance(j, dict) and isinstance(j.get("session"), list)):
        if j is not None:
            _log(run, "ccusage", "result=返回结构不对，保留上次缓存")
        with _lock:
            _meta["fail_at"] = now
        return False
    _merge_disk("refresh")  # 先并上盘上的登记，再算再写，绝不拿空内存覆盖
    payload = _apply(_index(j["session"]), now)
    _write(_store(), payload)
    _log(run, "refresh", f"ok rows={len(j['session'])} lines={len(payload['lines'])} took={time.time() - t0:.1f}s")
    return True


def _write(path, payload):
    try:
        safe_save.write(path, json.dumps(payload, ensure_ascii=False))
    except OSError as e:
        _log("-", "write", f"path={path} error={e}")


def _ts(v):
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def session_start(path):
    """transcript 路径 -> 会话开始的 epoch 秒；读不到（无文件/opencode）返回 None。
    只读头部：第一条带 timestamp 的记录；Codex 的 session_meta 用 payload.timestamp（线程真正开始时刻）。"""
    if not isinstance(path, str) or not path.endswith(".jsonl"):
        return None
    try:
        with open(path, "rb") as f:
            buf = f.read(HEAD)
        lines = buf.split(b"\n")
        if len(buf) >= HEAD:
            lines = lines[:-1]  # 读满了最后一段可能是半行
    except OSError:
        return None
    for raw in lines:
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(rec, dict) or not isinstance(rec.get("timestamp"), str):
            continue
        meta = rec.get("payload") if rec.get("type") == "session_meta" and isinstance(rec.get("payload"), dict) else {}
        return _ts(meta.get("timestamp")) or _ts(rec["timestamp"])
    return None


def start_of(pane, now=None):
    """看板行 -> 该会话启动时刻；按 (agent, sid) 缓存，取不到的 30 秒后才重试。"""
    now = time.time() if now is None else now
    k = (pane.get("agent"), pane.get("sid"))
    with _lock:
        hit = _starts.get(k)
    if hit and (hit[0] is not None or now - hit[1] < 30):
        return hit[0]
    from tower_app.features.web.core.mirror_transcript import transcript_path
    try:
        val = session_start(transcript_path(pane))
    except Exception as e:  # 一条坏 transcript 不能拖垮左栏
        _log("-", "start", f"agent={k[0]} sid={k[1]} error={type(e).__name__}: {str(e)[:100]}")
        val = None
    with _lock:
        if len(_starts) > 512:
            _starts.clear()
        _starts[k] = (val, now)
    return val


def _first_wait(now=None):
    """首轮前等多久：至少 FIRST_DELAY（等看板快照登记 sid）；盘上缓存还新就等到它满 EVERY，重启几次也不连着跑 ccusage。"""
    now = time.time() if now is None else now
    with _lock:
        at = _meta["at"]
    return max(FIRST_DELAY, EVERY - (now - at)) if at else FIRST_DELAY


def start():
    """进程启动调一次：先读上次落盘（sid 集合与金额），再起后台线程；重复调用不重复起。"""
    global _started, _stop
    with _lock:
        if _started:
            return
        _started = True
        ev = _stop = threading.Event()
    _merge_disk("start")
    background.every(refresh, EVERY, first=_first_wait(), name="line-cost", stop_event=ev)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()


def _merge_disk(step):
    """把盘上已登记的线并进内存（sid 取并集，盘上的旧会话不丢）。启动时调一次；每次 refresh 落盘前也调，
    这样从命令行或测试里单独跑 refresh 的进程（内存里没有看板登记）不会把整份登记表写成空的。"""
    try:
        j = json.loads(_store().read_text())
        with _lock:
            for k, e in (j.get("lines") or {}).items():
                if not isinstance(e, dict):
                    continue
                cur = _lines.setdefault(k, {"sids": {}, "seen": 0.0, "cost": None, "by_agent": {}})
                cur["sids"] = {**(e.get("sids") or {}), **cur["sids"]}  # 并集：先到的内存登记和盘上的旧会话都留
                cur["seen"] = max(cur["seen"], float(e.get("seen") or 0))
                if cur["cost"] is None:
                    cur["cost"], cur["by_agent"] = _num(e.get("cost")), dict(e.get("by_agent") or {})
                for x in ("start", "name"):
                    if x in e and x not in cur:
                        cur[x] = e[x]
            _meta["at"] = max(_meta["at"], float(j.get("at") or 0))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        _log("-", step, f"读缓存失败 {type(e).__name__}（首次启动属正常）")


def main(argv=None):
    """python3 -m tower_app.features.biz.quota.mirror_line_cost [小时数，默认 24]"""
    argv = sys.argv[1:] if argv is None else argv
    hrs = float(argv[0]) if argv else 24
    rows = over(hrs)
    for name, age, cost in rows:
        print(f"{name} — 已启动 {int(age // 3600)}h" + (f" · ≈${cost:.0f}" if cost is not None else ""))
    if not rows:
        print(f"没有启动满 {hrs:g} 小时的在线会话（数据来自 {_store()}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
