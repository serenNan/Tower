"""mirror_wait.py — 对话页长轮询：/s/<pane>/m?wait=<秒>&since=<token>。token = transcript 的 mtime_ns+size
（主页再加 subagents 文件和各会话状态；subagent 页加主 transcript），变了立刻返回，没变最多挂 MAXW 秒。
每个页面同时挂着的等待请求最多 LIMIT 个，超出立刻返回；herdr 状态按 1 秒缓存，不因等待而被打爆。"""
import hashlib, re, threading, time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import tower_app.features.sessions.ai as ai
import tower_app.features.web.home.mirror_pins as mirror_pins
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.sessions.runtimes.mirror_codex as mirror_codex
import tower_app.features.web.home.mirror_priority as prio
import tower_app.features.web.chat.mirror_subagents as sa
import tower_app.features.web.chat.awaiting_done as awaiting_done
from tower_app.features.web.core import mirror_plugins as plugins, ui_prefs


def todo_stamp(sid):
    return plugins.ask("progress.stamp", sid, default="", safe=True)
from tower_app.features.web.core.mirror_transcript import chain as transcript_chain, transcript_path

MAXW, LIMIT, STEP = 20, 4, 0.3
_lock, _n, _c = threading.Lock(), {}, [0.0, None, ""]


def params(target):
    """请求路径 -> (等待秒数 0~MAXW, since)；参数不合法按 0 / 空处理（即不等待）。"""
    q = parse_qs(urlsplit(target).query)
    w, s = q.get("wait", [""])[0], q.get("since", [""])[0]
    return (min(int(w), MAXW) if re.fullmatch(r"\d{1,2}", w) else 0), (s if re.fullmatch(r"[0-9a-f]{16}", s) else "")


def statuses(fn, ttl=1.0):
    """所有会话的 id=状态 串（后接台账与状态文件的修改时间）；fn 是 sessions()，ttl 秒内复用上次结果（换了 fn 就失效）。"""
    now = time.monotonic()
    with _lock:
        if _c[1] is fn and now - _c[0] < ttl:
            return _c[2]
    g = fn() or []  # 状态之外并上台账/状态文件的修改时间：排序、在等文字变了也要唤醒
    v = ";".join(f"{p['id']}={p.get('status', '')}{'/' + p['line'] + ('+bg' if p.get('line_bg') else '') if p.get('line') else ''}/{p.get('sid') or '-'}" for _, ps in g for p in ps) + "|" + prio.stamp(g) + "|" + mirror_pins.stamp()
    v += "|" + mirror_codex.stamp(g) + "|" + (mirror_plugins.ask("remind.stamp", default="0", safe=True) or "0") + f"|{ui_prefs.rev()}"  # 别端改了外观：挂着的请求立刻回，页面看到回包头的新版本号就去取
    with _lock:
        _c[:] = [now, fn, v]
    return v


def _st(f):
    try:
        s = f.stat()
        return f"{s.st_mtime_ns}-{s.st_size}"
    except (OSError, AttributeError):
        return "-"


def _chain_stamp(path):
    """Codex 分页链的版本戳（各段 path/区间/mtime/size + lineage 错误码）；非 codex 返回空串。"""
    try:
        chain = transcript_chain(path)
    except (OSError, TypeError, ValueError):
        return '!'
    return chain.stamp() if chain is not None else ''


def token(pane, st="", aid=None):
    """pane dict -> 16 位十六进制 token；aid 给了就是 subagent 页的（agent 文件 + 主 transcript）。"""
    path = transcript_path(pane)
    if ai.apart(pane):
        return hashlib.sha1((st + "|" + (ai.call(pane, "stamp", path) or "") + todo_stamp(pane.get("sid")) + awaiting_done.stamp(pane.get("sid"))).encode()).hexdigest()[:16]
    parts = [st, _st(Path(path)) if path else "-", str(int(time.time() // 30)), todo_stamp(pane.get("sid")), awaiting_done.stamp(pane.get("sid"))]  # 30 秒桶：「在跑」超时变「已停」要能唤醒；任务清单文件变了也要立刻下发
    if stamp := _chain_stamp(path):
        parts.append(stamp)  # 祖先段追加/新 fork 换段/lineage 报错都要唤醒
    if own := ai.owner(path):
        if st_val := ai.call(own, "stamp", path):
            parts += [st_val, str(int(time.time() // 2))]
    if aid:
        parts = [parts[1], parts[2], _st(sa.agent_file(path, aid))]
    else:
        for key in ai.keys():
            if ws := ai.call(key, "wait_stamp"):
                parts.append(ws)
        d = sa.agent_dir(path) if path else None
        parts += [f.name + _st(f) for f in sorted(d.glob("agent-*.jsonl"))[:50]] if d else []
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def hold(key, since, secs, tokfn, step=STEP):
    """token 还是 since 就每 step 秒查一次，最多 secs 秒；变了立刻返回。since 为空或该 key 已挂满 LIMIT 个就不等。"""
    if not (secs and since):
        return
    with _lock:
        if _n.get(key, 0) >= LIMIT:
            return
        _n[key] = _n.get(key, 0) + 1
    try:
        end = time.monotonic() + secs
        while time.monotonic() < end and tokfn() == since:
            time.sleep(max(0, min(step, end - time.monotonic())))
    finally:
        with _lock:
            _n[key] -= 1
