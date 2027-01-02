"""mirror_model_switch.py — 网页切会话的模型 / 思考档位（POST /s/<pane>/model，体 {"model": "sonnet"} 或 {"effort": "low"}）。

支持终端里的 Claude Code、Codex、agy；各自的命令、确认框和回执见 mirror_model_claude / _codex / _agy。Claude 和 agy 会把切换写进
全局默认设置，切完都要还原（见 mirror_model_settings；接入插件的在它自己的 SWITCH）；Codex 只管本会话。pi 不做：见提交说明。
流程：只认白名单值（命令串由常量拼，请求里的字符串从不进终端）→ 输入框是空的、没开菜单时才发 →
发 text、Enter；回车被吞（输入框还留着命令）就补一次 → 轮询读回确认生效，没生效就失败，不乐观更新 → 不管成败都还原全局默认。

在跑时也直接切（真会话实测：Claude、Codex 0.174.0、agy 1.6.4 都是 1～3 秒内生效，不打断这一轮；正在压缩、有排队消息时也行）。
Claude 的模型这一轮下一步就用，档位一轮内锁定、下一句起用；Codex 两样都是下一句起用。比空闲时多守四条：
- 随时可能弹确认框：按回车前重读输入框，正好是这条命令才按；对不上就不按，改成排队等空闲（mirror_model_pending）
- Codex / agy 用整段粘贴：逐字打进批准框，字母 p、y 会被当成「同意」
- Esc 会打断这一轮：只有认出是自己弹出来的切换框才按
- 屏幕和会话记录里随时有任务自己的输出：回执只认任务写不到的位置，而且命令得已经离开输入框"""
import json
import os
import re
import subprocess
import time

import tower_app.features.sessions.ai as ai
from tower_app.features.web.core import fail_log
import tower_app.features.web.chat.mirror_draft as mirror_draft
import tower_app.features.web.chat.mirror_effort_note as note
import tower_app.features.web.chat.mirror_model_catalog as catalog
import tower_app.features.web.chat.mirror_model_pending as pending
import tower_app.features.web.chat.mirror_model_settings as ms
import tower_app.features.web.chat.mirror_send as mirror_send
import tower_app.features.web.core.mirror_approve as appr


def _same(name, label):
    """底栏/记录里的模型名是否就是 label（忽略空格连字符差异，允许后缀）。"""
    s1 = re.sub(r"[^0-9a-z]", "", (name or "").lower())
    s2 = re.sub(r"[^0-9a-z]", "", (label or "").lower())
    return bool(s1) and (s1 == s2 or (name or "").strip().lower().startswith((label or "").lower() + " "))

EFFORTS = ("low", "medium", "high", "xhigh", "max")
IDLE, RUNNING = ("空闲", "做完"), "在跑"
LATER = "later"  # 现在切不了、等空闲再切（不算失败）
PASTE = "\x1b[200~{}\x1b[201~"  # 终端的「整段粘贴」：确认框会忽略它，输入框照收
WAIT_LOCK, POLLS, INTERVAL, RETRY_AT = 30, 60, 0.25, 7  # 排队等锁秒数 / 轮询次数 / 间隔秒 / 第几次轮询时检查回车是否被吞
LAND, LAND_EVERY = 10, 0.3  # 在跑时等打进去的字在输入框里露面：次数 / 间隔秒
WHO = {}
GONE = "这个模型已不在可选清单里，请重新选择"


def _own(rt):
    """接入插件写的切换办法；没有给 None。"""
    return ai.fact(rt, "SWITCH")


def runtimes():
    """能切的工具 -> 可选档位。"""
    return {key: own.EFFORTS for key in ai.keys() if (own := _own(key))}


def efforts(rt):
    return own.EFFORTS if (own := _own(rt)) else ()


def _who(rt):
    return WHO.get(rt) or getattr(_own(rt), "WHO", rt)


def _persists(rt):
    """会把切换写进全局默认设置：切前记、切后还原。"""
    return hasattr(_own(rt), "snapshot")


def models(rt):
    """这个运行时眼下可选的模型（每次现取，不写死版本）；id 给网页和接口用，arg 发给终端，label 是底栏里显示的名字。"""
    own = _own(rt)
    if not own:
        return ()
    if callable(getattr(own, "models", None)):
        return own.models()
    return catalog.models(rt, own.MODELS)


def by_id(rt):
    return {m["id"]: m for m in models(rt)}


def parse(d, rt="claude"):
    """请求体 -> ("model", id) / ("effort", 档)；不在该运行时的白名单或形状不对返回 None。"""
    if not (isinstance(d, dict) and len(d) == 1 and efforts(rt)):
        return None
    (k, v), = d.items()
    if isinstance(v, str) and ((k == "model" and v in by_id(rt)) or (k == "effort" and v in efforts(rt))):
        return k, v
    return None


def _herdr(*args):
    try:
        return subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _sleep(s):
    time.sleep(s)


def _box(pid, rt=None):
    """输入框里的字：空串=确认是空，None=认不出（多半开着菜单）。"""
    own = _own(rt)
    return own.input_text(appr_ansi(pid)) if own else None


def appr_ansi(pid):
    try:
        r = subprocess.run(["herdr", "pane", "read", pid, "--source", "visible", "--ansi"], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _screen(pid):
    """眼前这一屏。不要滚动历史：会话空闲时终端得往回翻，一次要 1 到 2 秒；旧确认行被顶出去时靠前后重叠对出新的。
    认不出的只有一种：重选当前这一档，且一模一样的旧确认行恰好同时滚出屏——会报「没生效」，不会切错。"""
    try:
        r = subprocess.run(["herdr", "pane", "read", pid, "--source", "visible"], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _tsize(pane):
    """记下会话记录当前长度，之后只看新增的部分；找不到记录返回 None。"""
    try:
        from tower_app.features.web.core.mirror_transcript import transcript_path
        path = transcript_path(pane)
        return (path, os.path.getsize(path)) if path else None
    except Exception:
        fail_log.note()
        return None


def _tnew(tok):
    if not tok:
        return ""
    try:
        with open(tok[0], "rb") as f:
            f.seek(tok[1])
            return f.read(4 << 20).decode("utf-8", "ignore")  # 在跑时几秒内能写进来几 MB 的工具结果
    except OSError:
        return ""


def _footer_model(rt, screen):
    own = _own(rt)
    if not own:
        return None
    got = own.footer(screen)
    return got[0] if isinstance(got, tuple) else got


def _command(rt, kind, value, by):
    return _own(rt).command(kind, value, by)


def _applied(rt, kind, value, new, screen, before, by, live=False):
    """读回：终端确认切成了没有。new 是会话记录新增的部分（有 TRACK_RECORD 的工具才传）。"""
    own = _own(rt)
    if getattr(own, "TRACK_RECORD", False):
        return own.applied(kind, value, by, screen, before, live, new)
    return own.applied(kind, value, by, screen, before, live)


def _rejected(rt, new, screen, before, live=False):
    """终端报的错；没有返回空串。"""
    own = _own(rt)
    if getattr(own, "TRACK_RECORD", False):
        return own.rejected(screen, before, live, new)
    return own.rejected(screen, before, live)


def _flat(s):
    return re.sub(r"\s+", "", s or "")  # 窄窗口会把命令折成两行


def _ours(box, cmd, live):
    """输入框里躺着的是不是这条命令；在跑时要一字不差，多出来的可能是别人刚接着打的。"""
    box, cmd = _flat(box), _flat(cmd)
    return box == cmd or not live and box.startswith(cmd)


def _cleanup(pid, rt, cmd, live):
    """没生效后收尾：命令还躺在输入框就清掉；输入框认不出（多半开了菜单）就按一次 Esc——在跑时只关自己弹出来的切换框。"""
    box = _box(pid, rt)
    if _ours(box, cmd, live):
        for _ in range(box.count("\n") + 1):  # ctrl+u 一次清一行
            _herdr("pane", "send-keys", pid, "ctrl+u")
    elif box is None and (not live or (callable(getattr(_own(rt), "dialog", None)) and _own(rt).dialog(_screen(pid)))):
        _herdr("pane", "send-keys", pid, "esc")


def _landed(pid, rt, cmd):
    """等打进去的命令在输入框里露面（机器忙时重画要一会儿），返回输入框里现在的字，去掉空白。
    一露面就得马上按回车：Codex 收到输入后 1 秒内不弹批准框，这段时间按下去才不会按在批准框上。"""
    for _ in range(LAND):
        box = _flat(_box(pid, rt))
        if _flat(cmd) in box:
            break
        _sleep(LAND_EVERY)
    return box


def _issue(pid, rt, cmd, live, typed):
    """打命令（typed=已经躺在输入框里，不用再打）、按回车；返回空串=按了，LATER=刚好弹出确认框所以没按，其余是失败原因。"""
    if not typed and not _herdr("pane", "send-text", pid, PASTE.format(cmd) if live and not getattr(_own(rt), "PLAIN_PASTE", False) else cmd):
        return "发送失败：herdr 没响应"
    _sleep(0.5)
    if live and (box := _landed(pid, rt, cmd)) != _flat(cmd):
        if _flat(cmd) in box:
            return f"终端里刚好有人在打字，没有切换；输入框里多出来的 {cmd} 请到终端删掉"
        stray = re.compile(r"\W*(?:\d+\.\s*)?" + re.escape(cmd))
        if any(stray.fullmatch(ln.strip()) for ln in _screen(pid).splitlines()[-8:]):  # 落进了刚弹出来的选择题「自己填」那一栏
            _herdr("pane", "send-keys", pid, "ctrl+u")
        return LATER
    if not _herdr("pane", "send-keys", pid, "Enter"):
        _herdr("pane", "send-keys", pid, "ctrl+u")
        return "没能按下回车，已按 ctrl+u 清掉输入框里的命令"
    return ""


def _wait(pane, rt, kind, value, cmd, tok, before, by, live):
    pid, confirmed = pane["id"], False
    for i in range(POLLS):
        _sleep(INTERVAL)
        new, screen = _tnew(tok), _screen(pid)
        if _applied(rt, kind, value, new, screen, before, by, live) and not (live and _ours(_box(pid, rt), cmd, live)):
            return True, ""
        if why := _rejected(rt, new, screen, before, live):
            not_now = getattr(_own(rt), "NOT_NOW", "")
            return False, LATER if live and not_now and not_now in why else f"{_who(rt)} 没接受：{why}"
        ask_fn = getattr(_own(rt), "asking", None)
        if not confirmed and callable(ask_fn) and ask_fn(screen, kind, value, by):  # 用户在网页上已经选定，只替他确认这一次
            confirmed = True
            _herdr("pane", "send-keys", pid, "Enter")
            continue
        if i == RETRY_AT and _ours(_box(pid, rt), cmd, live):  # 回车被吞：命令还在输入框里，补按一次（文字不重发）
            _herdr("pane", "send-keys", pid, "Enter")
    _cleanup(pid, rt, cmd, live)
    return False, "没生效：终端没有确认切换（读不到新的模型/档位），请到终端看一眼"


def _settings_file(rt):
    """切模型会改写的那份全局设置：给人看的路径。"""
    try:
        return str((_own(rt) or ms).path())
    except Exception:
        fail_log.note()
        return "全局设置"


def _snapshot(rt):
    try:
        return (_own(rt) or ms).snapshot()
    except Exception:
        fail_log.note()
        return None


def _restore(rt, snap):
    try:
        return (_own(rt) or ms).restore(snap)
    except Exception as e:  # noqa: BLE001 还原出任何错都要报，不能吞也不能让接口 500
        return False, f"{type(e).__name__}: {e}"


def _result(kind, value, ok, why, warn, by, next_turn):
    if not ok:
        return 502, why + (f"；{warn}" if warn else "")
    shown = by[value]["label"] if kind == "model" else value
    return 200, json.dumps({"ok": True, "kind": kind, kind: shown, "same": False, "next": next_turn, "warn": warn}, ensure_ascii=False)


def _run(pane, rt, kind, value):
    """写终端并读回 -> (状态码, 正文)；返回 None = 在跑时刚好弹了确认框、或这个版本在跑时不让切，改排队。"""
    pid, by, live = pane["id"], by_id(rt), pane.get("status") == RUNNING  # 清单在这一次切换里只取一次，中途更新不影响读回
    if kind == "model" and value not in by:  # 排队期间清单更新，这个模型下架了
        return 409, GONE
    cmd, box = _command(rt, kind, value, by), _box(pid, rt)
    if box is None:
        return 409, "读不到终端输入框（可能开着菜单或对话框），先到终端处理"
    typed = _flat(box) == _flat(cmd)  # 上次没来得及按回车的同一条命令
    if box and not typed:
        who = "总管" if pane.get("name") == "总管" else "这个会话"
        return 409, f"{who}在 Mac 终端的输入框里还留着一段没发出的字，暂未切换。请到 Mac 终端里按回车发出，或删掉这段字，再回来切换"
    before = _screen(pid)
    same_fn = getattr(_own(rt), "same", _same)
    if kind == "model" and not typed and same_fn(_footer_model(rt, before), by[value]["label"]):
        return 200, json.dumps({"ok": True, "kind": kind, "model": by[value]["label"], "same": True, "warn": ""}, ensure_ascii=False)
    persists = _persists(rt)  # 会把切换写进全局默认的，要切前记、切后还原
    snap = _snapshot(rt) if persists else None
    if persists and snap is None:
        return 502, f"读不到 {_settings_file(rt)}，不敢切（切了没法还原全局默认）"
    tok = _tsize(pane) if getattr(_own(rt), "TRACK_RECORD", False) else None
    try:
        err = _issue(pid, rt, cmd, live, typed)
        ok, why = (False, err) if err else _wait(pane, rt, kind, value, cmd, tok, before, by, live)
    finally:
        if persists:
            _sleep(0.3)  # 终端写完全局设置再还原
            rok, rwhy = _restore(rt, snap)
        appr.invalidate_screen(pid)  # 状态行读屏有几秒缓存，不清会把旧模型又送到页面上
    if why == LATER:
        return None
    if ok and tok:
        note.remember(*tok, kind, by[value]["arg"] if kind == "model" else value)  # 在跑时切换不写会话记录，状态行得靠这个记号；写了的话它一读到就作废
    warn = "" if not persists or rok else f"没能还原全局默认（{_settings_file(rt)}）：{rwhy}"
    next_turn = live and (getattr(_own(rt), "LIVE_DELAYED", False) or getattr(_own(rt), "LIVE_EFFORT_DELAYED", False) and kind == "effort")
    return _result(kind, value, ok, why, warn, by, next_turn)


def _busy(pane):
    """等确认必须先处理：切换命令会被确认框吃掉。"""
    if pane.get("status") == "等确认":
        return "会话在等确认，先处理确认框"
    return ""


def _same_session(pane, fresh):
    """锁内刷新出来的这份还是同一个会话吗：pane 号、sid、runtime 三项全一致才算。"""
    return bool(pane and fresh) and fresh.get("id") == pane.get("id") and fresh.get("sid") == pane.get("sid") and fresh.get("agent") == pane.get("agent")


def _queue(pane, req):
    """现在切不了（状态认不出 / 刚弹了确认框 / 这个版本在跑时不让切 / 前面还排着换模型）：只登记意向，等空闲再切。"""
    kind, value = req
    by = by_id(pane.get("agent")) if kind == "model" else {}
    if kind == "model" and value not in by:  # 校验之后、入队之前清单刚好更新
        return 409, GONE
    shown = by[value]["label"] if kind == "model" else value
    return 200, json.dumps(dict(pending.put(pane, *req), ok=True, queued=True, kind=kind, **{kind: shown}), ensure_ascii=False)


def _locked(pane, req, refresh, on_busy, ready=IDLE):
    """全局锁内的一步：拿 pane 锁 -> 实时刷新 -> 身份/状态复核 -> 写终端。

    refresh 必须在 pane 锁之后调：等锁期间会话可能换了人、开跑、弹确认，只有拿到锁后再看才看得见。
    ready 是这条路允许写终端的状态；on_busy(fresh) 决定现在切不了时是排队还是让位。
    """
    kind, value = req
    with mirror_draft.pane_lock(pane["id"]):
        fresh = (refresh() if refresh else pane)
        if not fresh:
            return 404, "找不到这个会话"
        if not _same_session(pane, fresh):
            return 409, "会话身份已变化，没有切换"
        if not efforts(fresh.get("agent")) or fresh.get("source") == "desktop" or fresh.get("readonly"):
            return 403, ai.no_stop(fresh) if ai.lost(fresh) else "这个工具不支持从网页切模型"
        if fresh.get("status") not in ready:
            return on_busy(fresh)
        out = _run(fresh, fresh.get("agent"), kind, value)
        return on_busy(fresh) if out is None else out


def _apply(pane, kind, value, refresh=None):
    """执行一条切换（worker 线程里跑）：拿全局锁 -> 拿 pane 锁 -> 刷新复核 -> 写终端。

    锁顺序先 global 后 pane，与即时路径一致。复核用的 pane 是拿到两把锁后刷新的实时快照，不吃 sessions 的
    2 秒缓存（调用方传 force）；等锁期间换人/变忙/弹确认一律不写终端。返回 None 表示现在不能跑，
    意向留着等下次刷新，既不算失败也不注入 slash。
    """
    with ms.hold(WAIT_LOCK) as got:
        if not got:
            return 503, "另一个切换还在进行，稍后再试"
        if pending.withdrawn(pane, kind):  # 等锁期间用户又直接切了同一类
            return None
        return _locked(pane, (kind, value), refresh, lambda fresh: None)


def deferred(pane, refresh=None):
    """状态刷新路径顺手推一把待执行意向；只做内存判断，真执行在一次性线程里，不拖住请求。"""
    return pending.trigger(pane, lambda p, k, v: _apply(p, k, v, refresh), IDLE) if pane else False


def switch(pane, body, refresh=None):
    """pane dict + 请求体 -> (状态码, 正文)；200 正文是 JSON，其余是给人看的原因。refresh：拿到两把锁后取实时 pane。"""
    if not pane:
        return 404, "找不到这个会话"
    rt = pane.get("agent")
    if not efforts(rt) or pane.get("source") == "desktop" or pane.get("readonly"):
        return 403, ai.no_stop(pane) if ai.lost(pane) else "这个工具不支持从网页切模型"
    req = parse(body, rt)
    if req is None:
        return 400, "bad request"
    if busy := _busy(pane):
        return 409, busy
    ready = (*IDLE, RUNNING)
    if pane.get("status") not in ready or req[0] == "effort" and pending.waiting(pane, "model"):
        return _queue(pane, req)  # 状态认不出；或前面还排着换模型——换模型会把档位带回默认，得跟在它后面
    pending.replaced(pane, req[0])  # 同一类以这次选的为准，免得空闲后又被旧的那条改回去
    with ms.hold(WAIT_LOCK) as got:
        if not got:
            return 503, "另一个切换还在进行，稍后再试"
        # 等锁期间弹了确认框/换了人：排队而不是硬写；复核在 pane 锁之后做，看的是实时快照。
        return _locked(pane, req, refresh, lambda fresh: _queue(fresh, req), ready)


def cancel(pane):
    """撤掉待执行意向（网页点「取消」）；撤到了返回 200。"""
    if not pane:
        return 404, "找不到这个会话"
    return (200, json.dumps({"ok": True, "cancelled": True}, ensure_ascii=False)) if pending.cancel(pane) else (409, "没有待执行的切换")
