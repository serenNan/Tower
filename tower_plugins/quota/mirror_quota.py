"""mirror_quota.py — 看板顶部「额度总览」：Claude Code / Codex / WorkBuddy 一次看全。
Claude 读 claude-hud 缓存（mirror_usage.quota，含 5 小时和每周）；Codex 读 ~/.codex/sessions 最新 rollout 的
rate_limits（窗口分钟数识别 5h/周）；WorkBuddy 的取数与后台刷新在 mirror_workbuddy_quota（独立只读模块）。
所有聚合结果缓存 15 秒，请求热路径只读内存/本地文件；翻 Codex 日志在后台做，页面先用上次的结果。"""
import html, os, threading, time
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import fail_log
import tower_app.features.web.chat.mirror_ctx as mirror_ctx
import tower_plugins.quota.mirror_usage as mirror_usage

try:
    import tower_plugins.quota.mirror_workbuddy_quota as wb
except ImportError:  # 独立模块还没合入时先降级成「暂不可用」，UI 照常渲染
    wb = None

try:
    import tower_plugins.quota.mirror_daily_usage as daily_usage
except ImportError:  # 额度页每天消耗表的后台采集，缺失时页面只少一张表
    daily_usage = None

try:
    import tower_plugins.quota.mirror_line_cost as line_cost  # 看板每条线的累计金额，后台每 30 分钟采集
except ImportError:
    line_cost = None

try:
    import tower_plugins.quota.mirror_magpie_accounts as macc  # 账号总数/启用数与 Codex 重置卡，只读本机 Magpie
except ImportError:
    macc = None

try:
    import tower_plugins.quota.mirror_quota_workbuddy as wbcard  # WorkBuddy 每号卡片渲染
except ImportError:
    wbcard = None

try:
    import tower_plugins.quota.mirror_quota_codex as codexcard  # Codex 卡的重置卡行
except ImportError:
    codexcard = None

try:
    import tower_plugins.quota.mirror_agy_quota as agy_quota  # agy 的三组额度（后台开临时 pane 采 /usage）
except ImportError:
    agy_quota = None

try:
    import tower_plugins.quota.mirror_codex_pool as codex_pool  # 同事的 codex-pool 号池（后台 ssh 只读取数）
except ImportError:
    codex_pool = None

TTL = 15
CODEX_STALE = 24 * 3600
_snap = {"at": 0.0, "data": None}
_codex_last = {"at": 0.0, "hit": None, "job": None}  # 上次翻 Codex 日志：时刻、(rows, mtime)、正在翻的线程
_wb_fail_at = 0.0
_lock = threading.Lock()

CSS = """.qsum{display:grid;grid-template-columns:minmax(0,1fr);align-items:start;gap:10px;padding:8px 4px 2px}
.qc{min-width:0;padding:9px 11px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
.qc.st{opacity:.62}
.qn{font-size:var(--fz-xs);font-weight:600;letter-spacing:.03em;color:var(--mute);text-transform:uppercase}
.qr{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;margin-top:3px}
.qv{font-size:var(--fz-s);color:var(--fg);white-space:normal;overflow-wrap:anywhere}
.qv b{font-size:var(--fz-t);font-weight:700;letter-spacing:-.01em}
.qv b.g{color:var(--run)}.qv b.o{color:var(--wait)}.qv b.r{color:var(--old)}
.qt{margin-top:3px;font-size:var(--fz-xs);line-height:1.45;color:var(--mute);white-space:normal}
.wb-c,.wb-p{display:block;margin-top:4px;font-size:var(--fz-xs);color:var(--mute)}
.wb-c b,.wb-p{color:var(--fg)}
.wb-s{display:block;margin-top:2px;font-size:var(--fz-xs);color:var(--mute)}.wb-s b{font-size:var(--fz-s)}
.wb-list{display:block;width:100%;min-width:0}
.wb-r{display:grid;grid-template-columns:minmax(0,1.4fr) 3em minmax(80px,.8fr) minmax(0,.8fr) minmax(0,.8fr) minmax(0,1.4fr);grid-template-areas:"name mode bar used balance dates";gap:6px 12px;align-items:center;margin-top:7px;padding-top:7px;border-top:1px solid var(--line);font-size:var(--fz-xs);min-width:0}
.wb-r>*{min-width:0;overflow-wrap:anywhere}
.wb-n{grid-area:name;overflow-wrap:anywhere;color:var(--fg);font-weight:600}
.wb-m{grid-area:mode;font-size:var(--fz-xs);color:var(--faint)}
.wb-b{grid-area:bar;display:block;position:relative;height:5px;border-radius:3px;background:var(--sunk);overflow:hidden}
.wb-b u{position:absolute;left:0;top:0;bottom:0;border-radius:3px;background:var(--run);text-decoration:none}
.wb-b u.o{background:var(--wait)}.wb-b u.r{background:var(--old)}
.wb-u{grid-area:used}.wb-v{grid-area:balance}.wb-t{grid-area:dates}
.wb-u,.wb-v,.wb-t{color:var(--mute);white-space:normal;font-variant-numeric:tabular-nums;line-height:1.45}
.wb-t span{display:block}.wb-v b{color:var(--fg)}
.qv.wa{font-size:var(--fz-xs);color:var(--mute)}
.qv.wa b{color:var(--fg);font-weight:600;font-size:inherit}
.qtrs{display:flex;flex-direction:column;gap:5px;margin-top:6px}
.qtr{display:flex;align-items:center;gap:8px;font-size:var(--fz-xs);color:var(--mute)}
.qtr-l{flex:none;color:var(--faint);white-space:nowrap}
.qbar{position:relative;flex:1;min-width:80px;max-width:260px;height:6px;border-radius:999px;background:var(--sunk);overflow:visible}
.qbar-t{position:absolute;left:0;top:0;bottom:0;border-radius:999px;background:color-mix(in srgb,var(--fg) 14%,transparent)}
.qbar-u{position:absolute;left:0;top:0;bottom:0;border-radius:999px;background:var(--run)}
.qbar-u.o{background:var(--wait)}.qbar-u.r{background:var(--old)}
.qbar-m{position:absolute;top:-2px;bottom:-2px;width:2px;margin-left:-1px;border-radius:1px;background:color-mix(in srgb,var(--fg) 68%,transparent)}
.qtr-s{flex:none;white-space:nowrap;font-variant-numeric:tabular-nums}.qtr-s.o{color:var(--wait)}.qtr-s.r{color:var(--old)}
@media (max-width:900px){.qsum{gap:8px;padding:8px 2px 0}.qc{padding:8px 10px}
.wb-r{grid-template-columns:minmax(80px,1fr) repeat(3,minmax(0,1fr));grid-template-areas:"name name name mode" "bar used balance dates"}}
@media (max-width:600px){.wb-r{grid-template-columns:minmax(64px,1fr) repeat(3,minmax(0,1fr));grid-template-areas:"name name name mode" "bar bar bar used" "balance balance dates dates";gap:6px 8px}}
"""


def _codex_sessions():
    home = Path(os.environ.get("TOWER_CODEX_HOME") or Path.home() / ".codex")
    return home / "sessions"


def _valid(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool)


def _cls(p):
    return "r" if p >= 80 else "o" if p >= 50 else "g"


def _when(ts, now):
    """unix 秒或 ISO 字符串 -> 同一天 HH:MM，否则 MM-DD HH:MM。"""
    try:
        t = datetime.fromtimestamp(float(ts)).astimezone() if _valid(ts) or (isinstance(ts, str) and ts.isdigit()) \
            else datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone()
        day = datetime.fromtimestamp(now).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    return t.strftime("%H:%M" if t.date() == day else "%m-%d %H:%M")


def _ago(sec):
    if sec < 60:
        return "刚刚"
    if sec < 3600:
        return f"{int(sec // 60)} 分钟前"
    if sec < 86400:
        return f"{int(sec // 3600)} 小时前"
    return f"{int(sec // 86400)} 天前"


def _claude(now):
    q = mirror_usage.quota(now)
    if not q:
        return None
    return {"five": q["five"], "five_at": q["five_at"], "seven": q["seven"], "seven_at": q["seven_at"],
            "age": q["age"], "stale": q["stale"]}


def _recent_rollouts(limit=8):
    """(path, mtime) 按新到旧；跳过空文件和读不到的。"""
    out = []
    try:
        for p in _codex_sessions().glob("**/rollout-*.jsonl"):
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size:
                out.append((p, st.st_mtime))
    except OSError:
        return []
    return sorted(out, key=lambda x: x[1], reverse=True)[:limit]


def _window(mins):
    if mins == 300:
        return "5 小时"
    if mins == 10080:
        return "本周"
    if _valid(mins) and mins % 60 == 0:
        return f"{int(mins // 60)} 小时"
    return f"{int(mins)} 分钟" if _valid(mins) else "额度"


def _codex_hit():
    """最近一份带额度的 rollout -> (rows, mtime)；没有返回 None。"""
    for path, mt in _recent_rollouts():
        _turn, _info, limits, _model_at = mirror_ctx._codex_latest(path)
        limits = limits if isinstance(limits, dict) else {}
        rows = []
        for key in ("primary", "secondary"):
            w = limits.get(key)
            if not isinstance(w, dict):
                continue
            used, mins, at = w.get("used_percent"), w.get("window_minutes"), w.get("resets_at")
            if _valid(used) and _valid(mins):
                rows.append((mins, max(0, min(100, round(used))), at))
        if not rows:
            continue
        rows.sort(key=lambda x: (0 if x[0] == 300 else 1 if x[0] == 10080 else 2, x[0]))
        return rows, mt
    return None


def _codex_scan():
    """后台翻一遍日志，记下结果并作废快照，页面下一轮轮询就换上新数。"""
    try:
        hit = _codex_hit()
    except Exception:  # 翻失败就留着上次的结果，下次再翻
        fail_log.note()
        hit = _codex_last["hit"]
    with _lock:
        _codex_last.update(at=time.time(), hit=hit, job=None)
        _snap["at"] = 0.0


def _codex_kick():
    """上次的结果过了 TTL 且没人在翻，就起一条后台线程去翻；返回正在翻的线程（没有就 None）。"""
    with _lock:
        if _codex_last["job"] is None and not 0 <= time.time() - _codex_last["at"] < TTL:
            job = threading.Thread(target=_codex_scan, daemon=True)
            job.start()   # 起不来就抛，不留一个永远「正在翻」的记号
            _codex_last["job"] = job
        return _codex_last["job"]


def _codex(now):
    """先用上次翻日志的结果，同时催后台再翻：日志有上千个，看板一忙翻一遍要十几秒，不能让打开页面的人等。"""
    job = _codex_kick()
    if job is not None and not _codex_last["at"]:
        job.join(1.0)   # 刚启动手里没有旧数：稍等一下，等不到就先显示「暂未读到」
    hit = _codex_last["hit"]
    if not hit:
        return None
    rows, mt = hit
    age = max(0.0, now - mt)
    expired = any(_valid(at) and at < now for _m, _u, at in rows)
    return {"rows": [{"label": _window(m), "used": u, "at": at} for m, u, at in rows],
            "age": age, "stale": expired or age > CODEX_STALE}




def _magpie(now):
    """账号计数与 Codex 重置卡；模块缺失或异常一律 None（渲染层写未知）。"""
    if macc is None:
        return None, None
    try:
        return macc.accounts(now), macc.codex_resets(now)
    except Exception:
        fail_log.note()
        return None, None


def _agy(now):
    """agy 三组额度：读 mirror_agy_quota 的缓存，模块缺失或读坏了都当没有。"""
    if agy_quota is None:
        return None
    try:
        return agy_quota.current(now)
    except Exception:
        fail_log.note()
        return None


def _pool(now):
    """codex-pool 号池：读后台缓存，模块缺失或读坏了都当没有。"""
    if codex_pool is None:
        return None
    try:
        return codex_pool.current(now)
    except Exception:
        fail_log.note()
        return None


def _pool_card(cur, now):
    """号池卡渲染；缓存字段不对等任何异常只丢这一张卡。"""
    if codex_pool is None:
        return ""
    try:
        return codex_pool.card(cur, now)
    except Exception:
        fail_log.note()
        return ""


def _workbuddy(now):
    if wb is None:
        return None
    try:
        return wb.current(now)
    except Exception:  # 独立模块异常不能拖垮整个看板
        fail_log.note()
        return {"value": "", "available": None, "age": 0, "stale": True, "source": "workbuddy-proxy", "reason": "unknown"}


def snapshot(now=None):
    """-> {"claude": ..., "codex": ..., "workbuddy": ...}，拿不到的项为 None；结果缓存 TTL 秒。"""
    now = time.time() if now is None else now
    with _lock:
        if _snap["data"] is not None and 0 <= now - _snap["at"] < TTL:
            return _snap["data"]
        seen = _codex_last["at"]
    accounts, resets = _magpie(now)
    data = {"claude": _claude(now), "codex": _codex(now), "workbuddy": _workbuddy(now),
            "agy": _agy(now), "pool": _pool(now), "wb_accounts": accounts, "codex_resets": resets}
    with _lock:
        # 算的途中后台刚好翻完日志：手里这份可能还是旧数，不当新鲜的存
        _snap["at"], _snap["data"] = now if _codex_last["at"] == seen else 0.0, data
    return data


def refresh_workbuddy(now=None):
    """后台线程未起时（独立进程/单次渲染）同步抓一次 WorkBuddy 额度，并作废快照缓存。

    只读本机代理、2 秒超时；失败返回 current() 的未知条目，不抛错。
    失败后 56 秒内不重试，避免渲染路径反复阻塞。"""
    global _wb_fail_at
    if wb is None:
        return None
    with _lock:
        failed_recently = _wb_fail_at and 0 <= time.time() - _wb_fail_at < 56
    if failed_recently:
        return _workbuddy(now)
    try:
        wb.refresh(now)
    except Exception:
        fail_log.note()
    with _lock:
        _wb_fail_at = 0.0 if (wb.current(now) or {}).get("reason") == "ok" else time.time()
        _snap["at"], _snap["data"] = 0.0, None
    return _workbuddy(now)


WEEK_SECS = 7 * 86400


def _ts(val):
    """unix 秒、数字串或 ISO 字符串 -> unix float；解析不了返回 None。"""
    if _valid(val):
        return float(val)
    if isinstance(val, str) and val.strip():
        s = val.strip()
        try:
            return float(s) if s.isdigit() else datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    return None


def _elapsed(resets_at, now, window=WEEK_SECS):
    """重置时间（unix 秒或 ISO 串）-> 当前周期已过时间百分比（0~100）；缺失或窗口异常返回 None。"""
    at = _ts(resets_at)
    if at is None or not _valid(now) or window <= 0:
        return None
    rem = at - now
    if rem > window * 1.1:
        return None
    return round(max(0.0, min(100.0, (window - rem) / window * 100.0)), 1)


def _track(label, used, elapsed, show_label=False):
    """带时间参照轨道的紧凑横条：底槽叠「已过时间」灰轨+竖线，上层画「已用额度」彩条。"""
    if not (_valid(used) and _valid(elapsed)):
        return ""
    u = max(0.0, min(100.0, float(used)))
    t = max(0.0, min(100.0, float(elapsed)))
    fast = u > t + 5
    cls = "r" if u >= 80 else "o" if fast else "g"
    pace = "偏快" if fast else "节奏稳"
    tip = _esc(f"{label}已用 {u:g}% · 周期时间已过 {t:g}%（{pace}）")
    lb = f'<span class="qtr-l">{_esc(label)}</span>' if show_label else ""
    return (f'<div class="qtr" title="{tip}">{lb}'
            f'<span class="qbar"><i class="qbar-t" style="width:{t:g}%"></i>'
            f'<i class="qbar-u {cls}" style="width:{u:g}%"></i>'
            f'<i class="qbar-m" style="left:{t:g}%"></i></span>'
            f'<span class="qtr-s {cls}">时间已过 {t:g}% · {pace}</span></div>')


def _pct(label, p):
    return f'<span class="qv">{label} ' + (f'已用 <b class="{_cls(p)}">{p:g}%</b>' if _valid(p) else "—") + "</span>"


def _claude_card(q, now):
    if not q:
        return _card("Claude Code", [_pct("5 小时", None), _pct("本周", None)], "未读到 claude-hud 缓存", False)
    ats = []
    if q["five"] is not None and q["five_at"]:
        ats.append(f"5 小时 {_when(q['five_at'], now)}")
    if q["seven"] is not None and q["seven_at"]:
        ats.append(f"周 {_when(q['seven_at'], now)}")
    sub = " · ".join(ats) + (" 重置" if ats else "")
    if q["stale"]:
        sub = (sub + " · " if sub else "") + f"{_ago(q['age'])}的数"
    tr = _track("本周", q["seven"], _elapsed(q["seven_at"], now))
    return _card("Claude Code", [_pct("5 小时", q["five"]), _pct("本周", q["seven"])], sub or "—", q["stale"], tr)


def _codex_card(q, now, resets=None):
    extra = codexcard.rows(resets, now) if codexcard is not None else []
    if not q:
        return _card("Codex", [_pct("本周", None)] + extra, "未读到会话额度", False)
    rows = [_pct(x["label"], x["used"]) for x in q["rows"]] + extra
    ats = [f"{x['label']} {_when(x['at'], now)}" for x in q["rows"] if x["at"]]
    sub = (" · ".join(ats) + " 重置") if ats else ""
    if q["stale"]:
        sub = (sub + " · " if sub else "") + ("已过重置时间" if any(x["at"] and x["at"] < now for x in q["rows"]) else f"{_ago(q['age'])}的数")
    elif q["age"] > 600:
        sub = (sub + " · " if sub else "") + f"{_ago(q['age'])}的数"
    trs = "".join(_track(x["label"], x["used"], _elapsed(x["at"], now)) for x in q["rows"] if "周" in x["label"])
    return _card("Codex", rows, sub or "—", q["stale"], trs)


_AGY_LABELS = ("Gemini 5 小时", "Gemini 本周", "Claude/GPT 5 小时", "Claude/GPT 本周", "Argon 本周")


def _agy_cell(group, key, label):
    """一组的一档：剩余百分比按「已用」口径画，同 Claude/Codex 卡。"""
    cell = (group or {}).get(key) if isinstance(group, dict) else None
    rem = cell.get("remaining") if isinstance(cell, dict) else None
    return _pct(label, round(100 - rem, 2) if _valid(rem) else None)


def _agy_track(group, label, now):
    cell = (group or {}).get("weekly") if isinstance(group, dict) else None
    rem = cell.get("remaining") if isinstance(cell, dict) else None
    at = cell.get("resets_at") if isinstance(cell, dict) else None
    return _track(label, round(100 - rem, 2) if _valid(rem) else None, _elapsed(at, now), show_label=True)


def _agy_card(q, now):
    """agy 卡：Gemini 5h/周、Claude&GPT 5h/周、Argon 周（面板上就这几档）。"""
    if not q:
        return _card("Antigravity", [_pct(label, None) for label in _AGY_LABELS], "未读到 /usage 采集缓存", False)
    groups = q.get("groups") or {}
    gemini, cg, argon = groups.get("gemini"), groups.get("claude_gpt"), groups.get("argon")
    rows = [_agy_cell(gemini, "five_hour", _AGY_LABELS[0]), _agy_cell(gemini, "weekly", _AGY_LABELS[1]),
            _agy_cell(cg, "five_hour", _AGY_LABELS[2]), _agy_cell(cg, "weekly", _AGY_LABELS[3]),
            _agy_cell(argon, "weekly", _AGY_LABELS[4])]
    ats = [f"5 小时 {_when(x['resets_at'], now)}" for x in ((gemini or {}).get("five_hour"), (cg or {}).get("five_hour"))
           if isinstance(x, dict) and x.get("resets_at")]
    ats += [f"周 {_when(x['resets_at'], now)}" for x in ((gemini or {}).get("weekly"), (cg or {}).get("weekly"),
                                                       (argon or {}).get("weekly"))
            if isinstance(x, dict) and x.get("resets_at")]
    sub = (" · ".join(ats) + " 重置") if ats else ""
    if q["stale"] or q["age"] > 600:      # 过两小时算过期，过十分钟也要标出「N 分钟前的数」
        sub = (sub + " · " if sub else "") + f"{_ago(q['age'])}的数"
    trs = "".join(_agy_track(g, lb, now) for g, lb in ((gemini, "Gemini 周"), (cg, "Claude/GPT 周"), (argon, "Argon 周")))
    return _card("Antigravity", rows, sub or "—", q["stale"], trs)


def _workbuddy_card(q, now, acct=None):
    """WorkBuddy 卡交给专职模块渲染（含每号进度条与账号统计）。"""
    if wbcard is None:   # 模块缺失：只有一句未知，不留第二套渲染
        return _card("WorkBuddy", ['<span class="qv">—</span>'], "未知", True)
    return wbcard.card(q or {}, acct, now)


def _esc(s):
    return html.escape(str(s))


def _card(name, rows, sub, stale, tracks=""):
    tr = f'<div class="qtrs">{tracks}</div>' if tracks else ""
    return f'<div class="qc{" st" if stale else ""}"><div class="qn">{name}</div><div class="qr">{"".join(rows)}</div>{tr}<div class="qt">{_esc(sub)}</div></div>'


def line(now=None):
    """看板顶部额度总览 HTML；三家都拿不到返回空串。内容同时进长轮询 token。"""
    now = time.time() if now is None else now
    d = snapshot(now)
    if not any(d.get(k) for k in ("claude", "codex", "workbuddy", "agy", "pool")):
        return ""
    return '<div class="qsum">' + _claude_card(d["claude"], now) + \
        _codex_card(d["codex"], now, d.get("codex_resets")) + \
        _pool_card(d.get("pool"), now) + \
        _workbuddy_card(d["workbuddy"], now, d.get("wb_accounts")) + \
        _agy_card(d["agy"], now) + "</div>"


def start():
    """镜像进程启动时调一次：交给 WorkBuddy 模块装缓存并起后台刷新线程（幂等）；起每天消耗采集线程。"""
    _codex_kick()  # 先翻好一遍 Codex 日志，第一个打开额度页的人不用等
    if wb is not None:
        wb.start()
    if daily_usage is not None:
        try:
            daily_usage.start()
        except Exception:  # 采集线程起不来不能拖垮看板启动
            fail_log.note()
    if line_cost is not None:
        try:
            line_cost.start()
        except Exception:
            fail_log.note()
    try:
        import tower_plugins.quota.mirror_session_days as session_days
        session_days.start()  # 消耗标签的按天会话用量：今天/昨天 30 分钟一轮，旧日子回填一次
    except Exception:
        fail_log.note()
    if codex_pool is not None:
        try:
            codex_pool.start()  # 号池额度每 10 分钟 ssh 只读取一次
        except Exception:
            fail_log.note()
    if agy_quota is not None:
        try:
            agy_quota.start()  # agy 额度每 30 分钟开临时 pane 采一次 `/usage`
        except Exception:
            fail_log.note()


def stop():
    """插件关闭时停掉所有额度与消耗后台采集线程。"""
    mods = [mirror_usage, wb, daily_usage, line_cost, codex_pool, agy_quota]
    try:
        import tower_plugins.quota.mirror_session_days as session_days
        mods.append(session_days)
    except ImportError:
        pass
    for mod in mods:
        if mod is not None and hasattr(mod, "stop"):
            try:
                mod.stop()
            except Exception:
                fail_log.note()
