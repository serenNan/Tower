"""mirror_status_line.py — 桌面输入框下方的四字段状态行：模型 / effort / 5h 额度 / 周额度。

唯一数据源是同 pane 此刻真实终端底部的固定 footer：读屏前后用 fresh `herdr pane get` 核同一 pane、sid、runtime、
terminal_id 且 scroll.offset_from_bottom 为 0；任一不符或有缺失直接四项未知，不拿历史/全局缓存兜底。
读屏复用 mirror_approve.read_screen 的同 pane 锁、5 秒 TTL、128 项缓存与短超时，带 binding 的缓存键隔离。
"""
import html, json, math, re, subprocess

import tower_app.features.sessions.ai as ai
from tower_app.features.web.core import fail_log
import tower_app.features.web.core.mirror_approve as appr
import tower_app.features.web.chat.mirror_draft as mirror_draft

UNKNOWN = {"model": None, "effort": None, "five": None, "seven": None, "source": "unknown"}
TIMEOUT = 1.5
QTY = r"\d{1,3}"


def _pct(n):
    n = int(n)
    return n if 0 <= n <= 100 else None


def _quota(n, kind):
    p = _pct(n)
    return {"pct": p, "kind": kind} if p is not None else None


PARSERS = {}


def _parser(runtime):
    return PARSERS.get(runtime) or ai.fact(runtime, "status_bar")


def binding_of(meta):
    """fresh pane 元数据 -> 不可变绑定指纹；字段缺失或形状不符返回 None（未知，不猜）。"""
    if not isinstance(meta, dict):
        return None
    session = meta.get("agent_session")
    sid = session.get("value") if isinstance(session, dict) else None
    scroll = meta.get("scroll")
    off = scroll.get("offset_from_bottom") if isinstance(scroll, dict) else None
    pid, runtime, term = meta.get("pane_id"), meta.get("agent"), meta.get("terminal_id")
    # 有的工具 herdr 报不出会话号（由工具自己生成），接入插件写明了才放宽会话号这一段，
    # 仍要求 pane / runtime / terminal 齐全且贴底（offset_from_bottom 为 0）；claude / codex 契约不变。
    lax = isinstance(runtime, str) and ai.fact(runtime, "NO_SESSION_ID", False)
    ok = (isinstance(pid, str) and pid and isinstance(runtime, str) and runtime
          and isinstance(term, str) and term
          and type(off) in (int, float) and off == 0
          and (lax or (isinstance(sid, str) and bool(sid))))
    return (pid, runtime, None if lax else sid, term) if ok else None


def _fresh(pid):
    """只对目标 pane 取 fresh 元数据；形状不符返回 None，不全局扫描。"""
    try:
        r = subprocess.run(["herdr", "pane", "get", pid], capture_output=True, text=True, timeout=TIMEOUT)
        if r.returncode != 0:
            return None
        meta = json.loads(r.stdout)["result"]["pane"]
    except Exception:
        fail_log.note()
        return None
    return meta if isinstance(meta, dict) and meta.get("pane_id") == pid else None


def _read(pid, bind):
    raw = appr.read_screen(pid, cached=True, timeout=TIMEOUT, binding=bind[1:])
    if raw is None:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return raw
    return doc.get("text") if isinstance(doc, dict) and isinstance(doc.get("text"), str) else None


def _display_st(st, rt):
    """只给展示补 runtime 元数据；未知（含 UNKNOWN 共享对象）也带上已知 runtime，绝不改动共享对象。"""
    out = dict(st) if isinstance(st, dict) else dict(UNKNOWN)
    rt = rt if isinstance(rt, str) and rt else None
    if "runtime" in out:
        return out
    return dict(out, runtime=rt) if rt else out


def status_line(expect):
    """期望绑定（sessions 的 pane dict 或 fresh 元数据）-> status_line；任何不可证一律四项未知。
    整个读前核验/读屏/读后核验都在同一 pane 的 RLock 内完成（RLock 可重入，read_screen 内部会再取）。"""
    # sessions 的压平结构只在入口标准化；fresh 元数据始终严格认 herdr 原始结构。
    meta = expect if isinstance(expect, dict) else {}
    pid = meta.get("pane_id") or meta.get("id")
    if "pane_id" not in meta:
        meta = dict(meta, pane_id=pid, agent_session={"value": meta.get("sid")})
    # runtime 只供展示：值取本次期望绑定里的同一会话 runtime，未知时退回已有绑定。
    exp = binding_of(meta)
    seen = exp[1] if exp else (meta.get("agent") if isinstance(meta.get("agent"), str) else None)
    if ai.can(seen, "status"):
        return ai.call(seen, "status", meta)
    if exp is None or not _parser(exp[1]):
        if isinstance(pid, str) and pid:
            with mirror_draft.pane_lock(pid):
                appr.invalidate_screen(pid)
        return _display_st(UNKNOWN, seen)
    with mirror_draft.pane_lock(pid):
        bind = binding_of(_fresh(pid))
        if bind != exp:
            appr.invalidate_screen(pid)
            return _display_st(UNKNOWN, seen)
        screen = _read(pid, bind)
        if screen is None or binding_of(_fresh(pid)) != bind:
            appr.invalidate_screen(pid)
            return _display_st(UNKNOWN, bind[1])
        return _display_st(_parser(bind[1])(screen.splitlines()) or UNKNOWN, bind[1])


def _cell(label, value):
    return f'<span class="mb-cell" title="终端观测"><span class="mb-k">{label}</span><b>{html.escape(value)}</b></span>'


def _quota_value(label, q):
    """未知只给「未知」：标签已单独占一段，value 不重复标签。"""
    if (not isinstance(q, dict) or type(q.get("pct")) not in (int, float)
            or not math.isfinite(q["pct"]) or not 0 <= q["pct"] <= 100
            or q.get("kind") not in ("used", "remaining")):
        return "未知"
    kind = "已用" if q.get("kind") == "used" else "剩余"
    return f"{kind}{int(q['pct'])}%"


def _text(st):
    model = str(st.get("model") or "").strip() or "未知"
    effort = str(st.get("effort") or "").strip() or "未知"
    return model, effort


def _ok_quota(q):
    """额度单元能不能画：pct 是 0-100 的实数、kind 认 used/remaining（agy 没有额度接口时这里是 None）。"""
    return (isinstance(q, dict) and type(q.get("pct")) in (int, float) and math.isfinite(q["pct"])
            and 0 <= q["pct"] <= 100 and q.get("kind") in ("used", "remaining"))


def display(st, runtime=None):
    """展示键值（Python/JS 归一源）：模型 / 思考 / 额度。Codex 只有三项，彻底不渲染 5h（不论有无值）。
    OpenCode 与 pi 没有 5h/周，改出一项「积分」= 本机全部 WorkBuddy 账号剩余/总量（两者同一个池）。"""
    st = st if isinstance(st, dict) else UNKNOWN
    rt = runtime if runtime is not None else st.get("runtime")
    model, effort = _text(st)
    cells = [("模型", model), ("思考", effort)]
    if rt == "agy":  # 有档位（--effort）；5h/周只在拿到 agy 额度缓存时才加，没有就只到「思考」
        for label, key in (("5h", "five"), ("周", "seven")):
            if _ok_quota(st.get(key)):
                cells.append((label, _quota_value(label, st[key])))
        return cells
    if rt in ("opencode", "pi"):
        cells.append(("积分", _credits_value(st.get("credits"))))
        return cells
    if not ai.fact(rt, "NO_5H", False):
        cells.append(("5h", f"{_quota_value('5h', st.get('five'))}"))
    cells.append(("周", f"{_quota_value('周', st.get('seven'))}"))
    return cells


def _g6(v):
    """6 位有效数字的定点输出（不用科学计数法），与前端 JS g6 同规则。极小值按 0，避免超长串。"""
    n = float(v)
    if n == 0 or not math.isfinite(n) or abs(n) < 1e-9:
        return "0"
    digits = min(100, max(0, 5 - math.floor(math.log10(abs(n)))))
    return f"{n:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{n:.0f}"


def _credits_value(c):
    """剩余/总量按 6 位有效数字展示（与前端 JS 同规则）；取不到给「未知」。"""
    if not isinstance(c, dict):
        return "未知"
    remaining, total = c.get("remaining"), c.get("total")
    if (not isinstance(remaining, (int, float)) or not isinstance(total, (int, float))
            or isinstance(remaining, bool) or isinstance(total, bool)
            or not math.isfinite(remaining) or not math.isfinite(total) or total <= 0):
        return "未知"
    return f"剩余 {_g6(remaining)}/{_g6(total)}"


def render(st, runtime=None):
    """status_line -> 首屏/轮询共用的 HTML（「终端观测」tooltip，不显示历史/上下文）。"""
    return "".join(_cell(k, v) for k, v in display(st, runtime))
