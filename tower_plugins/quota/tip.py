"""tip.py — 会话里的「额度快用完，建议换工具」：攒读数、算给哪个会话看、换工具交给交接插件。

读数、已点「先不换」的记录、换到一半的作业号都在 TOWER_QUOTA_TIP_FILE（默认 .local/quota-tip.json）；日志在旁边的 quota-tip.log。
"""
import json
import os
import threading
import time
from pathlib import Path

from tower_app.features.web.core import background, fail_log, log_rotate, mirror_plugins as plugins, mirror_preview, safe_save
from tower_plugins.quota import burn, mirror_agy_quota as agy, mirror_usage as usage

EVERY = 10 * 60
FRESH = 2 * 3600   # 比这旧的读数不拿来下结论
TTL = 30
NAMES = {"claude": "Claude", "agy": "Gemini"}
OTHER = {"claude": "agy", "agy": "claude"}
_lock = threading.RLock()
_cache = {"at": 0.0, "data": None}
_plans = {}
_stop = None


def _path():
    return Path(os.environ.get("TOWER_QUOTA_TIP_FILE") or log_rotate.log_dir() / "quota-tip.json")


def log(step, **fields):
    try:
        path = _path().with_suffix(".log")
        path.parent.mkdir(parents=True, exist_ok=True)
        log_rotate.rotate(path, 512 * 1024)
        with path.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} step={step} " + " ".join(f"{k}={v}" for k, v in fields.items()) + "\n")
    except OSError:
        pass  # 日志写不进不能拖垮会话页


def _load():
    try:
        got = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        got = {}
    except (OSError, ValueError) as exc:
        log("load", error=type(exc).__name__)
        got = {}
    got = got if isinstance(got, dict) else {}
    return {k: got[k] if isinstance(got.get(k), dict) else {} for k in ("points", "hidden", "jobs")}


def _change(edit):
    with _lock:
        data = _load()
        edit(data)
        safe_save.write(_path(), json.dumps(data, ensure_ascii=False))
        _cache["data"] = None


def readings(now):
    """-> {键: {used, reset, five}}，只含新鲜的读数。键：claude、agy:gemini、agy:claude_gpt、agy:argon。"""
    out = {}
    q = usage.quota(now)
    if q and q["age"] <= FRESH and q["seven"] is not None:
        out["claude"] = {"used": q["seven"], "reset": _stamp(q["seven_at"]), "five": q["five"]}
    cur = agy.current(now)
    if cur and cur["age"] <= FRESH:
        for group in agy.GROUPS:
            cells = cur["groups"].get(group) or {}
            week, five = cells.get("weekly") or {}, cells.get("five_hour") or {}
            if week.get("used") is not None:
                out[f"agy:{group}"] = {"used": week["used"], "reset": week.get("resets_at"), "five": five.get("used")}
    return out


def _stamp(value):
    from tower_plugins.quota.mirror_quota import _ts
    return _ts(value)


def sample(now=None):
    """后台每 10 分钟记一次读数，供推算最近的消耗速度。"""
    now = time.time() if now is None else now
    got = {k: r for k, r in readings(now).items() if r["reset"] and r["reset"] > now}

    def edit(data):
        for key, r in got.items():
            old = data["points"].get(key) or {}
            points = old.get("list") or [] if burn.same_cycle(old.get("reset"), r["reset"]) else []
            data["points"][key] = {"reset": r["reset"], "list": burn.add(points, now, r["used"])}
        data["hidden"] = {k: at for k, at in data["hidden"].items() if at > now}
        data["jobs"] = {k: j for k, j in data["jobs"].items() if now - j["at"] < 86400}
    _change(edit)


def start():
    global _stop
    with _lock:
        if _stop is not None:
            return
        _stop = threading.Event()
        background.every(sample, EVERY, first=20, name="quota-tip", stop_event=_stop)


def stop():
    global _stop
    with _lock:
        if _stop is not None:
            _stop.set()
        _stop = None


def _outlook(now):
    """-> (读数, 各家推算, 存档)；30 秒内复用，会话页每次轮询都会问。"""
    with _lock:
        if _cache["data"] is not None and 0 <= now - _cache["at"] < TTL:
            return _cache["data"]
        data, got = _load(), readings(now)
        calc = {}
        for key, r in got.items():
            old = data["points"].get(key) or {}
            points = old.get("list") or [] if burn.same_cycle(old.get("reset"), r["reset"]) else []
            calc[key] = burn.forecast(r["used"], r["reset"], points, now)
        _cache.update(at=now, data=(got, calc, data))
        return _cache["data"]


def _key(pane, calc, model_of):
    """这个会话在用哪份额度。agy 里几组模型分开算，先看有没有哪组告急，再去认模型。"""
    kind = pane.get("agent")
    if kind != "agy":
        return kind if kind in NAMES else ""
    if not any(calc.get(k) and calc[k]["state"] in ("soon", "gone") for k in calc if k.startswith("agy:")):
        return ""
    group = agy.group_for_model(model_of(pane) or "")
    return f"agy:{group}" if group else ""


def _target(kind):
    """换过去用什么起：交接插件给的第一个对得上的模型；没有就是现在换不了。"""
    want = OTHER[kind]
    for tool in plugins.ask("handover.switch_tools", kind, default=[], safe=True) or []:
        if tool["key"] != want:
            continue
        for m in tool["models"]:
            if want != "agy" or agy.group_for_model(m["id"]) == "gemini":
                return {"tool": want, "model": m["id"], "label": m["label"]}
    return None


def _plan(pane, now):
    """-> (换过去用什么起, 不能一键换的原因)；要翻台账和查装了哪些工具，30 秒内复用。"""
    hit = _plans.get(pane["sid"])
    if not hit or not 0 <= now - hit[0] < TTL:
        why = plugins.ask("handover.switch_blocked", pane, default="", safe=True)
        hit = now, (None if why else _target(pane["agent"]), why)
        if len(_plans) > 200:
            _plans.clear()
        _plans[pane["sid"]] = hit
    return hit[1]


def _row(name, got, now):
    warn = got["state"] != "ok"
    text = "已用完" if got["state"] == "gone" else f"约{burn.clock(got['empty'], now)}用完" if warn else f"够用到{burn.day(got['reset'], now)}重置"
    return {"name": name, "used": round(got["used"], 1), "time": round(got["time"], 1), "warn": warn, "text": f"已用 {got['used']:.0f}%，{text}"}


def _job(job):
    got = plugins.ask("handover.switch_status", job["id"], default=None, safe=True)
    if not got:
        return None
    return {"id": job["id"], "name": NAMES.get(job["tool"], ""),
            **{k: got[k] for k in ("stage", "busy", "reason", "new_pane", "can_cancel", "can_retry")}}


def info(pane, model_of, now=None):
    """这个会话要不要提示；不用提示返回 None。"""
    now = time.time() if now is None else now
    kind, sid = pane.get("agent"), pane.get("sid")
    if kind not in NAMES or not sid:
        return None
    readings_now, calc, data = _outlook(now)
    job = data["jobs"].get(sid)
    live = _job(job) if job else None
    if live:
        return {"pane": pane["id"], "job": live}
    key = _key(pane, calc, model_of)
    mine = calc.get(key)
    if not mine or mine["state"] not in ("soon", "gone") or max(data["hidden"].get(f"{sid}|{key}", 0), data["hidden"].get(sid, 0)) > now:
        return None
    name = {"agy:claude_gpt": "Agy 里的 Claude", "agy:argon": "Gemini Argon"}.get(key, NAMES[kind])
    other = OTHER[kind]
    other_key = "agy:gemini" if other == "agy" else other
    theirs = calc.get(other_key)
    good = burn.usable(theirs, mine, (readings_now.get(other_key) or {}).get("five"))
    gone, back = mine["state"] == "gone", f"{burn.day(mine['reset'], now)} 才重置"
    head = f"{name} 本周额度已用完" if gone else f"{name} 约{burn.clock(mine['empty'], now)}用完"
    to, why = _plan(pane, now) if good and not gone else (None, "")
    if not good:
        sub = f"{back}；{NAMES[other]} " + ("剩得也不多，不急的活先放一放" if theirs else "的额度暂时没读到，先不建议换")
    elif gone:
        sub = f"{back}；它写不了交接，可以新开一个 {NAMES[other]} 会话接着做"
    else:
        head += f"，建议换 {NAMES[other]}"
        sub = f"{back}；{NAMES[other]} 的余量够用到{burn.day(theirs['reset'], now)}重置"
        sub += "" if to else f"。{why or '这里没法一键换，可以新开一个会话接着做'}"
    rows = [_row(f"{name}（现在用的）", mine, now)] + ([_row(NAMES[other], theirs, now)] if theirs else [])
    return {"pane": pane["id"], "key": key, "title": head, "sub": sub, "rows": rows,
            "to": {**to, "name": NAMES[other]} if to else None}


def hide(pane, model_of, now=None):
    """「先不换」：这个会话在这一周期里不再提。"""
    now = time.time() if now is None else now
    _got, calc, _data = _outlook(now)
    key = _key(pane, calc, model_of)
    if calc.get(key):
        until = calc[key]["reset"]
        _change(lambda data: data["hidden"].__setitem__(f"{pane['sid']}|{key}", until))
        log("hide", pane=pane["id"], key=key)
    return 200, {"ok": True}


def switch(pane, model_of, now=None):
    """「换到 X」：按此刻的建议换；建议已经变了就不换，免得换到一个也快用完的。"""
    got = info(pane, model_of, now)
    if got and got.get("job"):
        return 200, {"ok": True, "tip": got}
    if not got or not got["to"]:
        return 409, {"error": "额度情况刚变了，现在不建议换，请刷新再看"}
    if mirror_preview.active():
        return 409, {"error": "预览里不真的换工具"}
    to = got["to"]
    code, res = plugins.ask("handover.switch", pane["id"], to["tool"], to["model"], default=(409, {"reason": "交接插件没打开"}))
    log("switch", pane=pane["id"], to=to["tool"], code=code, run=res.get("id") or "-", reason=str(res.get("reason") or "-")[:120])
    if code != 202:
        return code, {"error": res.get("reason") or "没换成，请稍后再试"}
    job = {"id": res["id"], "tool": to["tool"], "at": time.time()}
    _change(lambda data: data["jobs"].__setitem__(pane["sid"], job))
    return 200, {"ok": True, "tip": {"pane": pane["id"], "job": _job(job)}}


def follow(job_id, action):
    """看进度 / 重试 / 不换了。只认从提示条发起的作业。旧窗口关掉后也能查，所以按作业号找。"""
    sid, job = next(((s, j) for s, j in _load()["jobs"].items() if j["id"] == job_id), (None, None))
    if not job:
        return 404, {"error": "没有正在换的工具"}
    if action == "drop":  # 没换成又重试不了的：收起提示，不动交接作业
        got = _job(job) or {}
        if got.get("busy"):
            return 409, {"error": "正在换，等它完成"}

        def edit(data):
            data["jobs"].pop(sid, None)
            if got.get("stage") in ("done", "close_failed"):  # 已经换过去了，旧会话只是窗口没关，别再劝它换
                data["hidden"][sid] = time.time() + burn.WEEK
        _change(edit)
        return 200, {"ok": True}
    if action != "status":
        if mirror_preview.active():
            return 409, {"error": "预览里不真的换工具"}
        code, res = plugins.ask(f"handover.switch_{action}", job_id, default=(409, {"reason": "交接插件没打开"}))
        log(action, run=job_id, code=code, reason=str(res.get("reason") or "-")[:120])
        if code >= 400:
            return code, {"error": res.get("reason") or "没办成，请稍后再试"}
        if action == "cancel":
            _change(lambda data: data["jobs"].pop(sid, None))
            return 200, {"ok": True}
    return 200, {"ok": True, "job": _job(job)}


def safe_info(pane, model_of):
    try:
        return info(pane, model_of)
    except Exception:  # noqa: BLE001 提示算坏了不能拖累会话页
        fail_log.note()
        return None
