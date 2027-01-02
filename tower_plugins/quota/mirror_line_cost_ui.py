"""mirror_line_cost_ui.py — 「当前组长会话启动时长 · 整线累计金额」：采集登记（annotate）+ 渲染（pieces/fmt/span）+ 读缓存（of，台账页用）。

annotate 跑在 2 秒发现快照里：只做内存登记 + 读缓存（组长 transcript 头部一次性读，按 sid 缓存），不跑 ccusage。
一条线 = 台账号@created（line_ident）；成员（组长 + 登记的执行者）的 sid 都登记进线，换代后旧 sid 仍累计金额。
启动时长按当前组长会话算，换代/恢复自动归零；整线开线时长（台账 created 起）放 tooltip。
超 24h 琥珀（--wait）、超 48h 红（--old）；pi 算不出钱，写「未计价」。"""
import html, time

import tower_plugins.quota.mirror_line_cost as lc

H24, H48 = 24 * 3600, 48 * 3600
CSS = (".lc{font-style:normal;color:var(--faint);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}"
       ".lc.w1{color:var(--wait)}.lc.w2{color:var(--old)}")


def _created(s):
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M"))
    except (TypeError, ValueError):
        return None


def annotate(groups, now=None):
    """给每条台账线的所有成员挂 line_cost={age,line_age,start,cost,by_agent,unpriced,at}。"""
    now = time.time() if now is None else now
    roots = {}
    for _, ps in groups or []:
        for p in ps:
            ident = p.get("line_ident") or ("", "")
            if p.get("line_root") and ident[0]:
                roots.setdefault(p["line_root"], []).append(p)
    for root, ms in roots.items():
        ident = ms[0]["line_ident"]
        key = f"{ident[0]}@{ident[1]}"
        for p in ms:
            lc.register(key, p.get("sid"), p.get("agent"), now)
        lead = next((p for p in ms if p["id"] == root), None)
        start = lc.start_of(lead, now) if lead and lead.get("sid") else None
        if start:
            lc.note(key, start, lead.get("name") or "")
        created = _created(ident[1])
        d = {**lc.info(key, now), "start": start, "age": max(0.0, now - start) if start else None,
             "line_age": max(0.0, now - created) if created else None}
        for p in ms:
            p["line_cost"] = d


def _usd(c):
    return f"≈${c:.1f}" if c < 10 else f"≈${c:.0f}"


def _dur(sec):
    if sec is None:
        return "未知"
    return f"{int(sec // 86400)} 天 {int(sec % 86400 // 3600)} 小时" if sec >= 86400 else \
        f"{int(sec // 3600)} 小时" if sec >= 3600 else f"{int(sec // 60)} 分钟"


def _cost_text(d):
    cost, unpriced = d.get("cost"), d.get("unpriced") or []
    if unpriced and not cost:
        return "未计价"
    if cost is None:
        return "≈$—"
    return _usd(cost) + (" +未计价" if unpriced else "")


def pieces(d, now=None):
    """line_cost -> (启动时长, 金额, 分档 0/1/2, tooltip)；分档按启动时长。"""
    now = time.time() if now is None else now
    age = d.get("age")
    lvl = 2 if age is not None and age >= H48 else 1 if age is not None and age >= H24 else 0
    head = "—" if age is None else f"{int(age // 3600)}h" if age >= 3600 else f"{int(age // 60)}m"
    tip = [f"本会话启动 {_dur(age)}前" + (f"（{time.strftime('%m-%d %H:%M', time.localtime(d['start']))}）" if d.get("start") else ""),
           f"整线开线 {_dur(d.get('line_age'))}前"]
    if d.get("cost") is None:
        tip.append("累计金额：暂无（后台每 30 分钟采集一次）" if not d.get("unpriced") else "累计金额：未计价")
    else:
        by = "、".join(f"{a} ${c:g}" for a, c in sorted(d.get("by_agent", {}).items())) or "无"
        tip.append(f"累计 {_usd(d['cost'])}（估算，非订阅实扣）：{by}")
    if d.get("unpriced"):
        tip.append("未计价：" + "、".join(d["unpriced"]))
    if d.get("at") and d.get("cost") is not None:
        tip.append(f"金额更新于 {_dur(max(0, now - d['at']))}前")
    return head, _cost_text(d), lvl, "\n".join(tip)


def fmt(d, now=None):
    """line_cost -> (「27h · ≈$71」, 分档, tooltip)。"""
    head, cost, lvl, tip = pieces(d, now)
    return f"{head} · {cost}", lvl, tip


def of(task_id, created, now=None):
    """台账线（编号 + created）-> line_cost 字典；没采到返回 None。只读盘上缓存。"""
    now = time.time() if now is None else now
    d = lc.cached(f"{task_id}@{created}", now)
    if d is None:
        return None
    t = _created(created)
    return {**d, "line_age": max(0.0, now - t) if t else None}


def span(p, now=None):
    """看板行 -> `<i class="lc …">` 小字；没有 line_cost 返回空串。"""
    d = p.get("line_cost")
    if not isinstance(d, dict):
        return ""
    text, lvl, tip = fmt(d, now)
    return f'<i class="lc{f" w{lvl}" if lvl else ""}" title="{html.escape(tip, quote=True)}">{html.escape(text)}</i>'
