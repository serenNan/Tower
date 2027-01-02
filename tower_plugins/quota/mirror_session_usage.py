"""mirror_session_usage.py — 额度页「消耗」标签的会话排行计算：线名对照、范围、排行合并、合计。
数据是 mirror_session_days 落的按天会话用量（每行 = 某天里某个会话），这里只读不采。
名字：台账 tasks.json 的 session（当前组长）+ line-cost.json 记过的全部 sid（换代前的旧组长）→「#号 标题」；
没登记的 Claude 会话取 transcript 里最后一次 /rename 的标题，并标项目目录名，其余标来源。"""
import json, math, os, re, threading, time
from datetime import date, datetime, timedelta
from pathlib import Path

KEEP_DAYS = 60
_names = {"key": None, "map": {}}
_proj = {}
_lock = threading.Lock()
AGENTS = {"claude": "Claude", "codex": "Codex", "pi": "pi", "opencode": "OpenCode", "antigravity": "agy"}


def _root():
    try:
        import tower_app.features.web.core.mirror_docs as mirror_docs
        return mirror_docs.main_repo()
    except ImportError:
        return Path(__file__).resolve().parents[2]


def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else 0.0


def _ts(v):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _slim(r):
    """ccusage 一行 -> 存盘用的精简行；不合格返回 None。"""
    if not isinstance(r, dict) or not isinstance(r.get("period"), str):
        return None
    meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
    last = _ts(meta.get("lastActivity") or r.get("lastActivity"))
    tok = [int(_n(r.get(k))) for k in ("inputTokens", "outputTokens", "cacheCreationTokens", "cacheReadTokens")]
    if last is None or not sum(tok):
        return None
    models = []
    for m in r.get("modelBreakdowns") or []:
        if isinstance(m, dict) and m.get("modelName"):
            models.append({"m": str(m["modelName"]), "t": [int(_n(m.get(k))) for k in
                           ("inputTokens", "outputTokens", "cacheCreationTokens", "cacheReadTokens")],
                           "c": round(_n(m.get("cost")), 4), "u": bool(m.get("missingPricing"))})
    return {"sid": r["period"], "a": str(r.get("agent") or ""), "t": tok, "c": round(_n(r.get("totalCost")), 4),
            "last": last, "m": models}


# ccusage 价格表里没有的模型，按官网公开单价补估（美元 / 百万 token；顺序 输入, 输出, 写缓存, 重读缓存）。
# DeepSeek Flash：https://api-docs.deepseek.com/quick_start/pricing 高峰价（非高峰减半）；数据只到天分不出时段，取高峰价即上限。
EST_PRICES = (("deepseek", "flash", (0.3, 1.2, 0.3, 0.006), "DeepSeek 官价（高峰）"),)


def _est(name):
    n = str(name).lower()
    for a, b, price, label in EST_PRICES:
        if a in n and b in n:
            return price, label
    return None, ""


def priced(r):
    """未计价的行若模型在 EST_PRICES 里，按单价补上金额并标 est=来源说明；已有价格的不动。返回新行。"""
    if r.get("c") or not r.get("m"):
        return r
    models, total, label = [], 0.0, ""
    for m in r["m"]:
        price, lab = _est(m.get("m", "")) if not m.get("c") else (None, "")
        if price:
            c = sum(t * p for t, p in zip(m["t"], price)) / 1e6
            m = {**m, "c": round(c, 4), "u": False, "est": lab}
            label = lab
        total += m.get("c") or 0.0
        models.append(m)
    return {**r, "m": models, "c": round(total, 4), "est": label} if label else r


def _mtime(p):
    try:
        st = p.stat()
        return (st.st_mtime, st.st_size)
    except OSError:
        return None


def names():
    """sid -> {"label": "#F 标题", "hub": "personal|work", "key": 线键}；台账 + line-cost 两份文件按 mtime 缓存。"""
    tasks = Path(os.environ.get("TOWER_TASKS_FILE") or _root() / ".local" / "tasks.json")
    lc = Path(os.environ.get("TOWER_LINE_COST") or _root() / ".local" / "line-cost.json")
    key = (_mtime(tasks), _mtime(lc))
    with _lock:
        if _names["key"] == key:
            return _names["map"]
    out, hubs, titles = {}, {}, {}
    try:
        doc = json.loads(tasks.read_text())
        tl = [t for t in doc.get("tasks") or [] if isinstance(t, dict)]
        rel = [r for r in doc.get("released") or [] if isinstance(r, dict) and isinstance(r.get("restored"), dict)]
    except (OSError, ValueError, AttributeError):
        tl, rel = [], []
    for r in rel:   # 停放后恢复、现已关掉的线：台账 tasks 里没了，按恢复记录的「新编号@恢复时刻」补标题
        res = r.get("resume") if isinstance(r.get("resume"), dict) else {}
        tid, at = r["restored"].get("task_id"), res.get("created_at")
        if tid is not None and at and r.get("title"):
            k = f"{tid}@{at}"
            titles[k], hubs[k] = f"#{tid} {r['title']}", r.get("hub") or ""
    for t in tl:
        k = f"{t.get('id')}@{t.get('created')}"
        hubs[k] = t.get("hub") or ""
        if t.get("title"):   # 线名以台账标题为准：停放恢复的线 session 为空，line-cost 里记的是窗口自动标题
            titles[k] = f"#{t.get('id')} {t['title']}"
    try:
        for k, e in (json.loads(lc.read_text()).get("lines") or {}).items():
            if isinstance(e, dict):
                for sid in e.get("sids") or {}:
                    out[sid] = {"label": titles.get(k) or str(e.get("name") or "#" + k.split("@")[0]), "hub": hubs.get(k, ""), "key": k}
    except (OSError, ValueError, AttributeError):
        pass
    for t in tl:
        sid = t.get("session")
        if sid:
            k = f"{t.get('id')}@{t.get('created')}"
            out[sid] = {"label": f"#{t.get('id')} {t.get('title') or ''}".strip(), "hub": t.get("hub") or "", "key": k}
    with _lock:
        _names.update(key=key, map=out)
    return out


TITLE_RE = re.compile(rb'"customTitle":("(?:[^"\\]|\\.)*")')


def _title(path):
    """transcript 尾部 256KB 里最后一次 /rename 的标题（custom-title 记录）；没有返回空串。"""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 256 * 1024))
            hits = TITLE_RE.findall(f.read())
        return json.loads(hits[-1]).strip() if hits else ""
    except (OSError, ValueError):
        return ""


_where = {"at": 0.0, "map": {}}
WHERE_TTL = 600


def _locate(sid):
    """sid -> transcript 路径：~/.claude/projects 下全部 jsonl 一次扫完建索引，10 分钟内复用，不再逐个目录试探。"""
    now = time.time()
    with _lock:
        fresh = now - _where["at"] < WHERE_TTL
        hit = _where["map"].get(sid)
    if hit or fresh:
        return hit
    idx = {}
    try:
        with os.scandir(Path.home() / ".claude" / "projects") as top:
            for d in top:
                if d.is_dir():
                    with os.scandir(d.path) as it:
                        for f in it:
                            if f.name.endswith(".jsonl"):
                                idx[f.name[:-6]] = (d.name, f.path)
    except OSError:
        pass
    with _lock:
        _where.update(at=now, map=idx)
    return idx.get(sid)


def project(sid):
    """未登记的 Claude 会话 -> (项目目录名, 会话标题)，如 ("Tower", "工作总管")；找不到给空串。结果缓存。"""
    if sid in _proj:
        return _proj[sid]
    hit, loc = ("", ""), _locate(sid)
    if loc:
        name = loc[0].split("-Projects-")[-1].split("--claude-worktrees-")[0].lstrip("-") or loc[0]
        hit = (name, _title(loc[1]))
    if loc:  # 找不到不缓存：新开的会话等下次索引刷新就能补上项目名
        if len(_proj) > 4096:
            _proj.clear()
        _proj[sid] = hit
    return hit


def window(rows, days):
    """按天行 -> 以数据里最新的那天为截止日倒推 days 个自然日（None=全部）的行；返回 (行, 起, 止)。"""
    if not rows:
        return [], None, None
    end = max(date.fromisoformat(r["day"]) for r in rows)
    start = None if days is None else (end - timedelta(days=days - 1)).isoformat()
    picked = [r for r in rows if start is None or r["day"] >= start]
    first = min((r["day"] for r in picked), default=end.isoformat())
    return picked, date.fromisoformat(first), end


UUID_TAIL = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _label(r, nm):
    m = UUID_TAIL.search(r["sid"])   # Codex 的会话号是 2026/12/13/rollout-<时间>-<uuid>，台账只记 uuid
    hit = nm.get(r["sid"]) or (nm.get(m.group(0)) if m else None)
    if hit:
        return hit["label"], hit["hub"], hit["key"], ""
    src = AGENTS.get(r["a"], r["a"] or "?")
    if r["a"] == "claude":
        p, title = project(r["sid"])
        if title:
            return title, "", "", p
        return (f"{p} · 未登记会话" if p else "未登记 Claude 会话"), "", "", ""
    return f"{src} · 未登记会话", "", "", ""


def _merge_models(dst, models):
    for m in models or []:
        cur = dst.setdefault(m["m"], {"t": [0, 0, 0, 0], "c": 0.0, "u": False})
        cur["t"] = [a + b for a, b in zip(cur["t"], m["t"])]
        cur["c"] += m["c"]
        cur["u"] = cur["u"] or m["u"]


def rank(rows, group="session"):
    """范围内的行 -> 排好序的条目（按估算金额，再按 token）。group=line 时同一条线的多个会话合并。
    条目：{name, hub, src[], t[in,out,cw,cr], c, last, n, sids[], models{名: {t, c, u}}, by[{a, c, t}]（按 agent 汇总，金额降序，by[0]=主力）}"""
    nm = names()
    items = {}
    for r in rows:
        name, hub, key, proj = _label(r, nm)
        k = (key or r["sid"]) if group == "line" else r["sid"]   # 按线键合并：换代改名不裂行，撞名的不同线不误并
        e = items.setdefault(k, {"name": name, "hub": hub, "src": [], "t": [0, 0, 0, 0], "c": 0.0, "last": 0.0,
                                 "n": 0, "sids": [], "models": {}, "proj": proj, "key": k, "agents": {}})
        e["t"] = [a + b for a, b in zip(e["t"], r["t"])]
        e["c"] += r["c"]
        if r["sid"] not in e["sids"]:   # 同一会话跨几天是几行，只算一个会话
            e["sids"].append(r["sid"])
        e["n"] = len(e["sids"])
        if r["a"] not in e["src"]:
            e["src"].append(r["a"])
        ag = e["agents"].setdefault(r["a"], {"a": r["a"], "c": 0.0, "t": [0, 0, 0, 0]})
        ag["c"] += r["c"]
        ag["t"] = [a + b for a, b in zip(ag["t"], r["t"])]
        if hub and not e["hub"]:
            e["hub"] = hub
        if r["last"] > e["last"]:
            e["last"], e["name"] = r["last"], name
        _merge_models(e["models"], r["m"])
        if r.get("est"):
            e["est"] = r["est"]
    for e in items.values():
        e["by"] = sorted(e.pop("agents").values(), key=lambda x: (-x["c"], -sum(x["t"])))
    for e in items.values():   # 开着的会话：取第一个还在跑的成员；全没开就是已停
        states = [live_of(x) for x in e["sids"]]
        e["live"] = None if any(x is None for x in states) else next((x for x in states if x), {})
    return sorted(items.values(), key=lambda e: (-e["c"], -sum(e["t"])))


def totals(rows):
    """范围合计：{t[4], c, n: 会话数（跨天去重）, unpriced: 有 token 但给不出价的会话数}。"""
    t, c, per = [0, 0, 0, 0], 0.0, {}
    for r in rows:
        t = [a + b for a, b in zip(t, r["t"])]
        c += r["c"]
        per[r["sid"]] = per.get(r["sid"], 0.0) + r["c"]
    return {"t": t, "c": c, "n": len(per), "unpriced": sum(1 for v in per.values() if not v)}


def by_agent(rows):
    """范围内按来源（Claude / Codex / pi …）拆分：[{a, c, t[4], n 会话数, unpriced, models: [(名, c, t[4], 未计价)]}]，按金额降序。"""
    out = {}
    for r in rows:
        e = out.setdefault(r["a"], {"a": r["a"], "c": 0.0, "t": [0, 0, 0, 0], "sids": set(), "zero": {}, "models": {}})
        e["c"] += r["c"]
        e["t"] = [a + b for a, b in zip(e["t"], r["t"])]
        e["sids"].add(r["sid"])
        e["zero"][r["sid"]] = e["zero"].get(r["sid"], 0.0) + r["c"]
        if r.get("est"):
            e["est"] = r["est"]
        _merge_models(e["models"], r["m"])
    res = []
    for e in out.values():
        models = sorted(((n, m["c"], m["t"], m["u"]) for n, m in e["models"].items()), key=lambda x: (-x[1], -sum(x[2])))
        res.append({"a": e["a"], "c": e["c"], "t": e["t"], "n": len(e["sids"]), "est": e.get("est", ""),
                    "unpriced": sum(1 for v in e["zero"].values() if not v), "models": models})
    return sorted(res, key=lambda e: (-e["c"], -sum(e["t"])))


_live = {"at": 0.0, "map": {}}
LIVE_TTL = 60   # 快照 2 秒一次；超过 1 分钟没更新就当不知道，不乱标「已停」


def note_live(groups, now=None):
    """看板 2 秒发现快照里调：记下此刻还开着的会话 sid -> {pane, status, color}（只是内存替换）。"""
    m = {}
    for _, ps in groups or []:
        for p in ps:
            sid = p.get("sid")
            if sid and p.get("id"):
                m[str(sid)] = {"pane": p["id"], "status": p.get("status") or "", "color": p.get("color") or ""}
    with _lock:
        _live.update(at=time.time() if now is None else now, map=m)


def live_of(sid, now=None):
    """会话号 -> 开着就给 {pane, status, color}；不在快照里给 {}（已停）；快照太旧给 None（不知道）。"""
    now = time.time() if now is None else now
    with _lock:
        at, m = _live["at"], _live["map"]
    if not at or now - at > LIVE_TTL:
        return None
    u = UUID_TAIL.search(sid)
    return m.get(sid) or (m.get(u.group(0)) if u else None) or {}
