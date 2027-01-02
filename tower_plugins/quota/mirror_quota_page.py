"""mirror_quota_page.py — 独立额度总览页 /quota：复用 mirror_quota 的三家卡片、CSS、15 秒缓存和过期语义。
/quota/m 每 15 秒返回同一片段的 JSON（{html}），页面可见时轮询、隐藏暂停、恢复立即刷新、失败保留旧卡并提示；只读，不另建取数。
每天消耗表只展示 日期/来源/模型/Cost 四列；五个范围（最新一天 / 近 3 / 7 / 30 天 / 全部）一次性渲染成 tbody，
默认只显示「数据最新一天」（无 JS 也只显示它，靠 tbody[hidden]），切换与轮询保留选择都在前端做，不加接口、不改采集。"""
import html
import math
import time
from . import mirror_pool_forecast as pool, mirror_quota_dashboard as dashboard, mirror_quota_dashboard_css
from datetime import date, datetime

import tower_plugins.quota.mirror_daily_usage as mirror_daily_usage
import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_plugins.quota.mirror_quota as mirror_quota
import tower_plugins.quota.mirror_quota_page_js as mirror_quota_page_js
import tower_plugins.quota.mirror_quota_usage_view as usage_view
import tower_app.features.web.core.mirror_plugins as plugins
import tower_app.features.web.core.mirror_settings as mirror_settings
from tower_app.features.web.core.ui_theme import TOKENS

CSS = TOKENS + """.qp{max-width:1100px;margin:0 auto;padding:6px 14px calc(32px + env(safe-area-inset-bottom))}
.qh{display:flex;align-items:center;gap:12px;min-height:52px;padding:0 4px}.qh h1{font:600 18px/1 var(--sans);margin:0}
.qrf{margin-left:auto;min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.qrf[disabled]{opacity:.55;cursor:default}
.qst{padding:6px 6px 0;font-size:var(--fz-xs);color:var(--mute)}.qst.bad{color:var(--old)}""" + mirror_quota.CSS + mirror_nav.CSS + """
.cur{margin:14px 2px 4px}.cur .ch{display:flex;flex-wrap:wrap;gap:2px 10px;align-items:baseline;padding:0 2px 6px;font-size:var(--fz-xs);color:var(--mute)}
.cur .ch b{font-size:var(--fz-s);color:var(--fg);font-weight:600}.cur .ch .bad{color:var(--old)}
.cr-bar{display:flex;flex-wrap:wrap;gap:6px;padding:0 2px 8px}
.cr-bar button{min-height:34px;padding:0 12px;border:1px solid var(--line);border-radius:999px;background:transparent;color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.cr-bar button[aria-pressed=true]{background:var(--acc);border-color:var(--acc);color:var(--acc-fg)}
.cr-bar button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.cud{overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid var(--line);border-radius:10px;background:var(--card)}
.cut{width:100%;border-collapse:collapse;font-size:var(--fz-xs);white-space:nowrap}
.cut th{position:sticky;top:0;z-index:1;background:var(--card);text-align:left;font-weight:600;color:var(--mute);padding:7px 9px;border-bottom:1px solid var(--line)}
.cut td{padding:5px 9px;border-bottom:1px solid var(--line);color:var(--fg)}
.cut tr:last-child td{border-bottom:0}
.cut .num{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
.cut .cu-day td{font-weight:600;background:var(--sunk)}
.cut .cu-agent td{color:var(--mute)}.cut .cu-agent td:first-child{color:var(--faint)}
.cut .cu-agent .an{padding-left:20px;white-space:nowrap}
.cut td.md{white-space:normal;min-width:120px;max-width:280px;line-height:1.35}
.cut .cu-total td{font-weight:700;border-top:2px solid var(--line);background:var(--sunk)}
.cut .cu-total .num{color:var(--fg)}
.cut .cu-note td{color:var(--mute);font-size:var(--fz-xs);white-space:normal;border-bottom:0}
.cut .cu-note .bad{color:var(--old)}""" + usage_view.CSS

CSS += mirror_quota_dashboard_css.CSS
JS = mirror_quota_page_js.JS

# (键, 按钮文字, 自然日窗口) —— 窗口 None 表示「全部」；都以数据最新日为截止日倒推
RANGES = (("latest", "最新一天", 1), ("3d", "近 3 天", 3), ("7d", "近 7 天", 7),
          ("30d", "近 30 天", 30), ("all", "全部", None))
HEAD = ('<tr><th>日期</th><th>来源</th><th>模型</th><th class="num">Cost (USD)</th></tr>')


def fragment(rng='latest'):
    details = mirror_quota.line()
    lapsed = plugins.ask("quota.extra_section", default="", safe=True)
    if not details:
        return lapsed + '<div class="qc st">暂未读取到额度数据</div>' + dashboard.trend(rng)
    return (lapsed + dashboard.cards(mirror_quota.snapshot(), time.time()) +
            '<details class="qd-all" data-keep="all"><summary>全部账号、重置卡与模型额度</summary>' +
            details + '</details>' + dashboard.trend(rng))


def usage(rng="latest", group="session", agent='', order='cost', hub='all'):
    """「消耗」标签：范围条 + 合计 + 会话排行 + 每天消耗表。"""
    hub = hub if hub in usage_view.HUB else 'all'
    return usage_view.panel(rng, group, '' if agent or hub != 'all' else table(), agent, order, hub)


def _num(v):
    """有效数值：排除 bool / None / 字符串 / NaN / inf，避免格式化崩溃或显示 nan。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _usd(v):
    x = _num(v)
    return f"${x:,.2f}" if x is not None else ""


def _md(models):
    return html.escape(", ".join(str(m) for m in models or []) or "—")


def _when(ts):
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return "—"


def _day(p):
    try:
        return date.fromisoformat(str(p))
    except ValueError:
        return None


def _row(cls, first, agent, models, cost):
    return (f'<tr class="{cls}"><td class="an">{first}</td><td>{agent}</td><td class="md">{models}</td>'
            f'<td class="num">{cost}</td></tr>')


def split(days, rng):
    """按范围挑日行：截止日取数据里最大的日期（绝不用系统今天），乱序也按自然日倒推；返回 (选中日, 起止文字)。"""
    dated = sorted(((d, _day(d.get("period"))) for d in days), key=lambda x: (x[1] or date.min))
    dated = [(d, p) for d, p in dated if p is not None]
    if not dated:
        return [], ""
    end = dated[-1][1]
    span = dict((k, w) for k, _, w in RANGES)[rng]
    picked = [(d, p) for d, p in dated if span is None or (end - p).days < span]
    start = picked[0][1] if picked else end            # dated 已按日期升序，首个就是范围起点
    return [d for d, _ in picked], f"{start} ~ {end}"


def _unpriced(days, totals, all_range):
    """未计价模型：按范围内各行的 modelBreakdowns.missingPricing 收集；「全部」再并入原 totals 的声明。"""
    names = []
    for d in days:
        for a in d.get("agents") or []:
            for m in a.get("modelBreakdowns") or []:
                n = m.get("modelName")
                if m.get("missingPricing") and n and str(n) not in names:
                    names.append(str(n))
    for n in (totals.get("unpricedModels") or []) if all_range else []:
        if str(n) not in names:
            names.append(str(n))
    return names


def _body(days, rng, totals):
    """一个范围的 tbody：日期汇总行 + 来源子行 + 合计行 + 范围说明。合计只加日汇总行，绝不再加子行。"""
    picked, span = split(days, rng)
    rows = []
    for day in picked:
        # 默认文本表的日期汇总行 Models 列为空（模型只在来源子行显示），这里照原样留空
        rows.append(_row("cu-day", html.escape(str(day.get("period") or "—")), "All", "", _usd(day.get("totalCost"))))
        for a in day.get("agents") or []:
            models = [m.get("modelName") for m in a.get("modelBreakdowns") or []]
            rows.append(_row("cu-agent", "", html.escape(str(a.get("agent") or "—")), _md(models), _usd(a.get("totalCost"))))
    if rng == "all":
        money = _usd(totals.get("totalCost"))          # 全部范围优先用原 totals，不重算
    else:
        vals = [x for x in (_num(d.get("totalCost")) for d in picked) if x is not None]
        money = _usd(sum(vals)) if vals else ""        # 全拿不到就留空，不伪造 $0.00
    rows.append(_row("cu-total", "合计", "", "", money))
    bits = [f"范围 {span}"] if span else []
    bad = _unpriced(picked, totals, rng == "all")
    if bad:
        bits.append('<span class="bad">未计价模型：' + html.escape(", ".join(bad)) + "</span>")
    if bits:
        rows.append(f'<tr class="cu-note"><td colspan="4">{" · ".join(bits)}</td></tr>')
    return "".join(rows)


def table(now=None):
    """「每天消耗」表：五个范围各一个 tbody，服务端默认只露出最新一天（数据最新日，不是系统今天）。"""
    d = mirror_daily_usage.daily(now)
    if not d or not (d["data"].get("daily") or []):
        return ('<div class="cur"><div class="ch"><b>每天消耗</b><span>每 2 小时更新</span></div>'
                f'<div class="cud"><table class="cut">{HEAD}</table></div>'
                '<div class="ch">暂未读取到消耗数据</div></div>')
    data = d["data"]
    days, totals = data.get("daily") or [], data.get("totals") or {}
    bar = "".join(f'<button type="button" data-r="{k}" aria-pressed="{str(k == "latest").lower()}">{label}</button>'
                  for k, label, _ in RANGES)
    body = "".join(f'<tbody data-r="{k}"{" hidden" if k != "latest" else ""}>{_body(days, k, totals)}</tbody>'
                   for k, _, _ in RANGES)
    bits = ["每 2 小时更新", f"最后成功 {_when(d['at'])}"]
    if d["failed"]:
        bits.append(f"<span class=\"bad\">采集失败 {_when(d['fail_at'])}，显示上次数据</span>")
    if d["stale"]:
        bits.append(f"<span class=\"bad\">已过期（{int(d['age'] // 60)} 分钟未更新）</span>")
    bits.append("估算金额，不是订阅账单")
    return (f'<div class="cur"><div class="ch"><b>每天消耗</b><span>{" · ".join(bits)}</span></div>'
            f'<div class="cr-bar" role="group" aria-label="时间范围">{bar}</div>'
            f'<div class="cud"><table class="cut"><thead>{HEAD}</thead>{body}</table></div></div>')


def _pct_cls(p):
    return "r" if p >= 80 else "o" if p >= 50 else "g"


def quota_summary(now=None):
    """提取各运行器轻量额度摘要，供派活分工卡只读展示与 15 秒轮询同步（只读现有 snapshot 缓存，不新采集，不做建议）。"""
    d = mirror_quota.snapshot(now) or {}
    out = {}
    c = d.get("claude")
    if isinstance(c, dict):
        parts, vals = [], []
        for k, lab in (("five", "5h"), ("seven", "周")):
            v = _num(c.get(k))
            if v is not None:
                parts.append(f"{lab} {v:g}%")
                vals.append(v)
        if vals:
            mx = max(vals)
            out["claude"] = {"pct": round(mx), "cls": _pct_cls(mx), "text": " · ".join(parts),
                             "stale": bool(c.get("stale"))}
    cx = d.get("codex")
    if isinstance(cx, dict) and cx.get("rows"):
        parts, vals = [], []
        for r in cx["rows"]:
            v = _num(r.get("used")) if isinstance(r, dict) else None
            if v is not None:
                parts.append(f"{r.get('label') or '额度'} {v:g}%")
                vals.append(v)
        if vals:
            mx = max(vals)
            out["codex"] = {"pct": round(mx), "cls": _pct_cls(mx), "text": " · ".join(parts),
                            "stale": bool(cx.get("stale"))}
    if isinstance(d.get('pool'), dict) and d['pool'].get('disabled'):
        out['codex_pool'] = dict(pct=0, cls='', stale=False, text='已停用')
    elif d.get('pool'):
        info = pool.summary(d['pool'], time.time() if now is None else now)
        used = info['used']
        if used is not None:
            out['codex_pool'] = dict(pct=round(used), cls=_pct_cls(used), stale=bool(d['pool'].get('stale')),
                                     text=f'{info["count"]} 号平均余 {100-used:.1f}%'.replace('.0%', '%'))
    wb = d.get("workbuddy")
    if isinstance(wb, dict):
        rem, stale = _num(wb.get("remaining")), bool(wb.get("stale"))
        if rem is not None:
            # 只要缓存里有真实余额，即使 stale（超 5 分钟）也如实显示数值，不误报「暂不可用」
            if rem <= 0:
                out["pi"] = {"pct": 100, "cls": "" if stale else "r", "text": "已用完", "stale": stale}
            else:
                val = (wb.get("value") or "").strip() if isinstance(wb.get("value"), str) else ""
                val = val or f"{rem:g} credits"
                cls = "" if stale else ("o" if rem < 200 else "g")
                out["pi"] = {"pct": 0, "cls": cls, "text": f"余 {val}", "stale": stale}
    ag = d.get("agy")
    if isinstance(ag, dict) and isinstance(ag.get("groups"), dict):
        groups_out = {}
        for gname, gdata in ag["groups"].items():
            if not isinstance(gdata, dict):
                continue
            parts, vals = [], []
            for k, lab in (("five_hour", "5h"), ("weekly", "周")):
                cell = gdata.get(k)
                rem = _num(cell.get("remaining")) if isinstance(cell, dict) else None
                if rem is not None:
                    used = round(100 - rem, 1)
                    parts.append(f"{lab} {used:g}%")
                    vals.append(used)
            if vals:
                mx = max(vals)
                groups_out[gname] = {"pct": round(mx), "cls": _pct_cls(mx), "text": " · ".join(parts),
                                     "stale": bool(ag.get("stale"))}
        if groups_out:
            out["agy"] = groups_out
    return out


def feed(tab="left", rng=None, group="session", agent='', order='cost', hub='all'):
    """/quota/m JSON：当前标签的片段 + 轻量额度摘要，只读现有缓存。t=use 给消耗标签，其余给剩余额度。"""
    if tab == 'roles':
        return {'summary': quota_summary()}
    rng = rng or 'latest'
    body = usage(rng, group, agent, order, hub) if tab == 'use' else fragment(rng)
    return {"html": body, "summary": quota_summary()}


TABS = (("left", "qb", "总览"), ("use", "qu", "消耗排行"), ("roles", "qr", "派活分工"))


def _tabs(has_roles=True):
    items = TABS if has_roles else tuple(t for t in TABS if t[0] != "roles")
    return "".join(f'<button type="button" role="tab" id="qt-{k}" data-t="{k}" aria-controls="{pid}" '
                   f'aria-selected="{str(k == "left").lower()}" tabindex="{0 if k == "left" else -1}">{lab}</button>'
                   for k, pid, lab in items)


def page(csrf=""):
    box, script = plugins.ask("quota.extra_modal", default=("", ""), safe=True)
    roles = plugins.ask("quota.roles_panel", quota_summary(), default=None, safe=True)
    css = CSS + (roles.get("css", "") if roles else "") + plugins.ask("quota.extra_css", default="", safe=True)
    roles_section = f'<section class="qpanel" id="qr" role="tabpanel" aria-labelledby="qt-roles" hidden>{roles["card"]}</section>' if roles else ""
    roles_js = roles.get("js", "") if roles else ""
    return mirror_settings.inject(
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
        f'<title>额度总览</title><style>{css}</style></head><body class="tn-pad" data-csrf="{csrf}">'
        f'<main class="qp"><header class="qh"><h1>额度总览</h1>'
        '<button type="button" class="qrf" id="qrf">立即刷新</button></header>'
        f'<nav class="qtabs" role="tablist" aria-label="额度页分区">{_tabs(bool(roles))}</nav>'
        f'<p class="qst" id="qs" role="status"></p>'
        f'<section class="qpanel" id="qb" role="tabpanel" aria-labelledby="qt-left">{fragment()}</section>'
        f'<section class="qpanel" id="qu" role="tabpanel" aria-labelledby="qt-use" hidden>{usage()}</section>'
        f'{roles_section}</main>{box}'
        f'{mirror_nav.head("/quota")}</body>{JS}{script}{roles_js}</html>')
