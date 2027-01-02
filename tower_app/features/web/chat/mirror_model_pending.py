"""mirror_model_pending.py — 现在切不了的模型 / 思考档切换意向（延后切换）。

在跑时一般也直接切（见 mirror_model_switch），只有切不了的才排到这里：状态认不出、打字时刚好弹了确认框、这个版本
在跑时不让切，或要换档位而前面还排着换模型。只登记意向，等这个 pane 下一次自己进入空闲时再走即时切换路径（mirror_model_switch._run），生效与否
照样靠读回验证——不乐观更新、不假成功、失败原因回显在菜单上。

意向按 pane 分 kind 各存一条（model / effort）：先选模型 A 再选思考 high 两条都留着，按 model → effort 的顺序应用；
同一个 kind 再选一次就以最后一次为准。模型切换会让档位回到该模型默认档，所以 effort 一定在 model 之后发，
并且按切换后的终端读回判定兼容性——目标模型不接受这个档位就如实报失败，不假装档位已切。

意向绑真实会话身份（pane id + sid + runtime）：pane 号被复用、会话换了线程或换了 runtime 一律作废，宁可不切也不
切错人。失败只记一次，等用户下次动手才重排，不自动重试。

执行时机：由已有的状态刷新路径顺手触发（会话 feed 渲染时调 trigger）。trigger 只做内存判断，真执行交给一个
一次性 daemon 线程（一个 pane 同时最多一个），绝不在请求线程里跑读回轮询——否则长轮询那份 feed 会被拖住十几秒。
没有常驻队列线程、没有守护进程、没有定时器。

锁规矩：本模块 LOCK 只在读写小字典时短暂持有，绝不跨着调用 run()（那边按「全局锁 -> pane 锁」的既有顺序加锁），
所以不会形成反向依赖死锁。
"""
import threading
import time
from itertools import count

LOCK = threading.RLock()
STORE = {}  # pid -> {pid, rt, sid, ts, items: {kind: {value, state, error, rev}}}
KINDS = ("model", "effort")  # 应用顺序：先模型后档位
KEEP = 300  # done/failed 的结局留 5 分钟给界面显示，之后自动清掉
INFLIGHT = set()  # 正在跑的 pane，避免同一 pane 起两个执行线程
REV = count(1)  # 每次登记都换一个代次：值相同也算新意向（重选/撤了再选回要能再跑一次）


def reset():
    with LOCK:
        STORE.clear()
        INFLIGHT.clear()


def _key(pane):
    return pane.get("id") if isinstance(pane, dict) else None


def _same_owner(rec, pane):
    """这批意向还是这个会话的吗：pane 号、sid、runtime 三项全一致才算。"""
    return bool(rec and pane) and rec["pid"] == _key(pane) and rec["sid"] == pane.get("sid") and rec["rt"] == pane.get("agent")


def _rec(pane):
    rec = STORE.get(_key(pane))
    if rec and not _same_owner(rec, pane):
        STORE.pop(_key(pane), None)  # 换人了：就地作废，绝不留给下一个人
        return None
    return rec


def _new(pane):
    return {"pid": _key(pane), "rt": pane.get("agent"), "sid": pane.get("sid"), "ts": time.time(), "items": {}}


def put(pane, kind, value):
    """登记（同 kind 覆盖、别的 kind 保留）并返回视图。每次登记都换新代次：旧执行的收尾只认它自己那一代。"""
    with LOCK:
        STORE[_key(pane)] = _rec(pane) or _new(pane)
        rec = STORE[_key(pane)]
        rec["items"][kind] = {"value": value, "state": "queued", "error": "", "rev": next(REV)}
        rec["ts"] = time.time()
    return view(_key(pane))


def cancel(pane):
    """撤掉还没执行的意向（kind=None 撤全部）；撤到了返回 True。"""
    with LOCK:
        rec = _rec(pane)
        if not rec:
            return False
        gone = [k for k, it in rec["items"].items() if it["state"] == "queued"]
        for k in gone:
            rec["items"].pop(k, None)
        if not rec["items"]:
            STORE.pop(_key(pane), None)
        return bool(gone)


def replaced(pane, kind):
    """用户又直接切了同一类：旧的排队、失败提示、后台线程已领走还没写的都作废（已经在写的先写完，这次排在它后面写）。"""
    with LOCK:
        rec = _rec(pane)
        if rec and rec["items"].pop(kind, None) and not rec["items"]:
            STORE.pop(_key(pane), None)


def _state(pane, kind):
    rec = _rec(pane)
    return rec["items"].get(kind, {}).get("state") if rec else None


def waiting(pane, kind):
    """这一类还有没有没切完的（排着或正在切）。"""
    with LOCK:
        return _state(pane, kind) in ("queued", "running")


def withdrawn(pane, kind):
    """后台线程领走这一项之后，它被 replaced 作废了：等到锁也别写。"""
    with LOCK:
        return _key(pane) in INFLIGHT and _state(pane, kind) != "running"


def view(pid):
    """这个 pane 现有意向的视图；没有返回 None。items 按应用顺序排列。"""
    with LOCK:
        rec = STORE.get(pid)
        if not rec:
            return None
        items = [{"kind": k, "value": it["value"], "state": it["state"], "error": it["error"]}
                 for k, it in sorted(rec["items"].items(), key=lambda kv: KINDS.index(kv[0]))]
    when = "next-turn" if any(i["state"] in ("queued", "running") for i in items) else "now"
    return {"items": items, "when": when}


def snapshot(pane):
    _expire()
    return view(_key(pane)) if _key(pane) else None


def _expire():
    now = time.time()
    with LOCK:
        for pid in [p for p, r in STORE.items() if all(i["state"] in ("done", "failed") for i in r["items"].values()) and now - r["ts"] > KEEP]:
            STORE.pop(pid, None)


def _claim(pane, idle):
    """空闲且有个 queued 项就认领它（按 model -> effort 只取一件，标成 running）；否则返回 None。

    返回的 rev 是这次执行的身份：收尾只认它，值相同的重选也不会被旧执行当成自己那份。"""
    with LOCK:
        rec = _rec(pane)
        if not rec or pane.get("status") not in idle:
            return None
        for k in KINDS:  # 顺序即优先级：模型切换会让档位回到默认档，所以必须在档位之前
            it = rec["items"].get(k)
            if it and it["state"] == "queued":
                it["state"] = "running"
                return {"kind": k, "value": it["value"], "rev": it["rev"]}
    return None


def _drop(pane, kind, rev, error="", done=False):
    """收尾一项：成功就删掉，失败留个带原因的结局。

    只动自己那一代：执行期间这项被重选/撤掉再选回（代次变了）就什么都不做——旧执行既不能吞掉新意向，
    也不能把新意向标成失败。"""
    with LOCK:
        rec = STORE.get(_key(pane))
        it = (rec or {}).get("items", {}).get(kind)
        if not it or it["rev"] != rev or it["state"] != "running":
            return
        if done:
            rec["items"].pop(kind, None)
        else:
            it.update(state="failed", error=error[:200])
        rec["ts"] = time.time()
        if not rec["items"]:
            STORE.pop(_key(pane), None)


def _give_back(pane, kind, rev):
    """这次先不跑（执行前复核发现会话忙/换人）：把这项放回 queued，留给下一次刷新，不算失败也不丢。"""
    with LOCK:
        rec = STORE.get(_key(pane))
        it = (rec or {}).get("items", {}).get(kind)
        if it and it["rev"] == rev and it["state"] == "running":
            it["state"] = "queued"


def run(pane, run_one, idle):
    """同步执行（worker 线程与单测共用）：逐项跑到没有可执行的为止。

    run_one(pane, kind, value) -> (code, body)，返回 None 表示现在不能跑（执行前复核发现会话变忙或换了人）。
    前一项失败或暂缓就停下，后面的项原样留在 queued（界面上看得出哪项没跑）。成功即收掉自己的那一代。
    返回最终视图；一件都没跑返回 None。
    """
    ran = False
    while (item := _claim(pane, idle)):
        ran = True
        try:
            out = run_one(pane, item["kind"], item["value"])
        except Exception as e:  # noqa: BLE001 切档出任何错都要落到界面上，不能吞也不能让刷新 500
            out = (502, f"{type(e).__name__}: {e}")
        if out is None:
            _give_back(pane, item["kind"], item["rev"])
            break
        code, body = out
        _drop(pane, item["kind"], item["rev"], error=str(body), done=code == 200)
        if code != 200:
            break
    return (view(_key(pane)) or {"items": [], "when": "now"}) if ran else None  # 全成功时 store 已清空，仍要说「跑过」


def trigger(pane, run_one, idle):
    """状态刷新路径调用：只做内存判断，真的执行交给一次性 daemon 线程。返回是否起了执行。

    没有意向、不是这个会话、还没空闲、已有执行在跑，都立刻返回 False，不碰终端也不阻塞。
    """
    pid = _key(pane)
    if not pid or pane.get("status") not in idle:
        _expire()
        with LOCK:
            _rec(pane)  # 顺手把换人的意向作废
        return False
    with LOCK:
        rec = _rec(pane)
        if not rec or pid in INFLIGHT or not any(it["state"] == "queued" for it in rec["items"].values()):
            return False
        INFLIGHT.add(pid)
    threading.Thread(target=_worker, args=(pane, run_one, idle), daemon=True, name=f"mirror-model-pending-{pid}").start()
    return True


def _worker(pane, run_one, idle):
    try:
        run(pane, run_one, idle)
    finally:
        with LOCK:
            INFLIGHT.discard(_key(pane))


def _find(groups, pid):
    """从会话分组快照里取这个 pane 的最新一份（没有就是会话不在了）。"""
    return next((p for _, panes in groups or [] for p in panes if p.get("id") == pid), None)


def tick(pane, groups):
    """状态刷新路径的一行入口：推进排队中的意向，并返回给前端看的视图（没有意向返回 None）。

    groups 是 mirror_sessions.sessions 这类返回 [(标签, [pane…])] 的可调用对象：只做内存判断立刻返回，真执行在
    一次性线程里，而且 worker 拿锁后会再调一次它取真实身份/忙闲——等锁期间换了人、变忙都拦得住。
    """
    if not pane:
        return None
    import tower_app.features.web.chat.mirror_model_switch as switch
    trigger(pane, lambda p, k, v: switch._apply(p, k, v, lambda: _find(groups(), p["id"])), switch.IDLE)
    return snapshot(pane)
