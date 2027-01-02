"""mirror_quota_usage_view.py — 额度页「消耗」标签：范围条 + 四个合计 + 会话排行（按会话/按线、搜索、展开看模型拆分）+ 每天消耗表。
数据只读 mirror_session_usage 的缓存；每天消耗表沿用 mirror_quota_page.table()（五个范围都在，前端按当前范围显隐）。
数据按天（mirror_session_days），范围内各天相加；排行一次只渲染当前范围 + 分组的前 LIMIT 条，余下合成一行「其余 N 个」；金额是 ccusage 按 API 价折算的估算，非订阅实扣。"""
import html
from urllib.parse import quote
from datetime import datetime

import tower_plugins.quota.mirror_session_days as sd
import tower_plugins.quota.mirror_session_usage as su
from tower_plugins.quota import mirror_quota_rank as layout
from tower_app.features.web.home.mirror_agent_icons import icon

RANGES = (("latest", "最新一天", 1), ("3d", "近 3 天", 3), ("7d", "近 7 天", 7), ("30d", "近 30 天", 30), ("all", "全部", None))
GROUPS = (("session", "按会话"), ("line", "按任务线"))
LIMIT, FOLD = 60, 7
SEG = (("cr", 3, "重读缓存"), ("cw", 2, "写入缓存"), ("in", 0, "输入"), ("out", 1, "输出"))   # (类名, t 下标, 说明)
HUB = {"personal": "个人", "work": "工作"}
ICON_KEY = {"claude": "claude", "codex": "codex", "pi": "pi", "opencode": "opencode", "antigravity": "agy"}   # 数据来源名 -> 图标名
HIT_WARN, HIT_BIG = 85, 5e6   # 缓存命中率低于 85% 且本行 token ≥ 500 万才标橙

CSS = """
.qtabs{display:flex;gap:4px;margin:2px 4px 4px;padding:3px;border-radius:12px;background:var(--sunk);width:max-content;max-width:100%;overflow-x:auto}
.qtabs button{min-height:36px;padding:0 16px;border:0;border-radius:9px;background:transparent;color:var(--mute);font:inherit;font-size:var(--fz-s);font-weight:600;cursor:pointer;white-space:nowrap}
.qtabs button[aria-selected=true]{background:var(--card);color:var(--fg);box-shadow:0 1px 3px rgba(0,0,0,.12)}
.qtabs button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.qpanel[hidden]{display:none}
.uz{margin:10px 2px 4px}.uz .cr-bar{flex-wrap:nowrap;overflow-x:auto;padding:0 2px 10px;scrollbar-width:none}.uz .cr-bar button{flex:none}
.uz .cur .cr-bar{display:none}
.ut{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:0 2px 12px}
.ut div{padding:9px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);min-width:0}
.ut span{display:block;font-size:var(--fz-xs);color:var(--mute)}
.ut b{display:block;font-size:var(--fz-t);font-weight:700;letter-spacing:-.01em;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ut small{display:block;font-size:var(--fz-xs);color:var(--faint);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
@media (max-width:640px){.ac .amt{display:none}.ut{grid-template-columns:repeat(2,minmax(0,1fr))}.ud{padding-left:12px}.uq{max-width:none}.ur .un{flex-wrap:wrap;row-gap:3px}.ur .un b{flex:1 0 calc(100% - 16px);min-width:0}.ul .ur>summary{gap:4px 8px;padding:9px 10px;grid-template-columns:22px minmax(0,1fr) auto;grid-template-areas:"i n c" "i b b" "i m s"}.ur .un .tg.hb:empty{display:none}.ur .um{white-space:normal}.um .mi{white-space:nowrap}.ur .us{align-self:end}.ur .uc small{display:block;margin:0;text-align:right}}
.uh{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:4px 2px 8px}
.uh>b{font-size:var(--fz-s);font-weight:600}
.useg{display:inline-flex;padding:2px;border-radius:9px;background:var(--sunk)}
.useg button{min-height:30px;padding:0 11px;border:0;border-radius:7px;background:transparent;color:var(--mute);font:inherit;font-size:var(--fz-xs);font-weight:600;cursor:pointer}
.useg button[aria-pressed=true]{background:var(--card);color:var(--fg);box-shadow:0 1px 2px rgba(0,0,0,.1)}
.uq{flex:1 1 160px;max-width:260px;min-height:32px;margin-left:auto;padding:0 11px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s)}
.ulg{display:flex;flex-wrap:wrap;gap:4px 12px;margin:0 2px 8px;font-size:var(--fz-xs);color:var(--mute)}
.ulg i{display:inline-block;width:9px;height:9px;margin-right:4px;border-radius:2px;vertical-align:-1px}
.s-cr{background:color-mix(in srgb,var(--faint) 55%,transparent)}.s-cw{background:var(--wait)}.s-in{background:var(--run)}.s-out{background:var(--done)}
.ul{border:1px solid var(--line);border-radius:12px;background:var(--card);overflow:hidden}
.ur{border-bottom:1px solid var(--line)}.ur:last-of-type{border-bottom:0}
.ur>summary{display:grid;grid-template-columns:26px minmax(0,1fr) 7.5em 9.5em;grid-template-areas:"i n s c" "i b b b" "i m m m";gap:3px 10px;padding:9px 12px;cursor:pointer;list-style:none}
.ur>summary::-webkit-details-marker{display:none}
.ur>summary:hover{background:var(--sel)}
.ur>summary:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.ur[open]>summary{background:var(--sunk)}
.ui{grid-area:i;align-self:start;padding-top:2px;font:600 var(--fz-xs)/1.6 var(--mono);color:var(--faint);text-align:right}
.un{grid-area:n;min-width:0;display:flex;align-items:baseline;gap:6px;overflow:hidden}
.un b{flex:0 1 auto;min-width:4.5em;font-size:var(--fz-s);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg{flex:none;white-space:nowrap;padding:0 6px;border-radius:999px;background:var(--sunk);color:var(--mute);font-size:calc(var(--fz-xs) * .92);font-style:normal;line-height:1.6}
.tg.p{background:var(--yousoft);color:var(--you)}.tg.st{color:var(--faint)}.sd{flex:none;align-self:center;width:8px;height:8px;border-radius:50%;border:1.5px solid var(--faint)}.sd.on{border:0;background:var(--c);box-shadow:0 0 0 3px color-mix(in srgb,var(--c) 22%,transparent)}.ugo{flex:none;padding:0 8px;border-radius:999px;border:1px solid color-mix(in srgb,var(--c,var(--run)) 50%,transparent);color:var(--c,var(--run));font-size:calc(var(--fz-xs) * .92);line-height:1.5;text-decoration:none;white-space:nowrap}.ugo:hover{background:color-mix(in srgb,var(--c,var(--run)) 14%,transparent)}.tg.w{background:color-mix(in srgb,var(--oth) 16%,transparent);color:var(--oth)}
.us{grid-area:s;display:flex;justify-content:flex-end;align-items:center;min-width:0}
.tg.hb{width:2.6em;text-align:center;padding:0}.tg.hb:empty{visibility:hidden}
.uc{grid-area:c;text-align:right;font:600 var(--fz-s) var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap}
.uc small{margin-left:6px;font-weight:400;color:var(--mute)}
.ub{grid-area:b;height:8px;border-radius:4px;background:var(--sunk);overflow:hidden}
.ub span{display:flex;height:100%;min-width:2px;border-radius:4px;overflow:hidden}.ub i{display:block;height:100%}
.um{grid-area:m;font-size:var(--fz-xs);color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.um .hit{color:var(--run);font-weight:600}.um .hit.low{color:var(--wait)}
.ag{display:inline-block;flex:none;align-self:center;width:16px;height:16px;background:var(--c,var(--mute));-webkit-mask-size:contain;mask-size:contain;-webkit-mask-position:center;mask-position:center;-webkit-mask-repeat:no-repeat;mask-repeat:no-repeat}
.ag.off{--c:var(--faint);opacity:.6}.ag.unk{--c:var(--mute)}
.ags{flex:0 1 auto;min-width:0;display:flex;flex-wrap:wrap;gap:3px 4px}
.ac{flex:none;display:inline-flex;align-items:center;gap:3px;padding:0 6px 0 4px;border-radius:999px;font-size:calc(var(--fz-xs) * .92);line-height:1.6;color:var(--mute);white-space:nowrap}
.ac .ag{width:12px;height:12px;--c:currentColor}
.ac.main{background:color-mix(in srgb,var(--acc) 14%,transparent);color:var(--fg);font-weight:700}
.ud{padding:4px 12px 12px 48px;font-size:var(--fz-xs);color:var(--mute)}
.ud table{width:100%;border-collapse:collapse;white-space:nowrap}
.ud th{text-align:left;font-weight:600;padding:5px 8px 5px 0;border-bottom:1px solid var(--line)}
.ud td{padding:4px 8px 4px 0;color:var(--fg)}.ud .num{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
.ud .tw{overflow-x:auto}.ud p{margin:6px 0 0}
.ul.fold .ur.more{display:none}
.ul .hit-none{display:none}
.uf{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:9px 12px;border-top:1px solid var(--line);font-size:var(--fz-xs);color:var(--mute)}
.uf button{flex:none;white-space:nowrap;min-height:30px;padding:0 12px;border:1px solid var(--line);border-radius:999px;background:transparent;color:var(--fg);font:inherit;font-size:var(--fz-xs);cursor:pointer}
.ul:not(.fold) .uf button{display:none}
.ue{padding:18px 12px;text-align:center;font-size:var(--fz-s);color:var(--mute)}
.un0{display:none;padding:14px 12px;text-align:center;font-size:var(--fz-s);color:var(--mute)}.ul.q0 .un0{display:block}
.uz .cur{margin-top:18px}
.ua{margin:0 2px 14px;border:1px solid var(--line);border-radius:12px;background:var(--card);overflow:hidden}
.ua>h3{margin:0;padding:9px 12px 4px;font-size:var(--fz-s);font-weight:600}
.ua details{border-top:1px solid var(--line)}.ua details:first-of-type{border-top:0}
.ua summary{display:grid;grid-template-columns:minmax(70px,1.1fr) minmax(0,3fr) auto;align-items:center;gap:4px 12px;padding:8px 12px;cursor:pointer;list-style:none}
.ua summary::-webkit-details-marker{display:none}.ua summary:hover{background:var(--sel)}
.ua .an{font-weight:600;font-size:var(--fz-s);white-space:nowrap}
.ua .ab{height:8px;border-radius:4px;background:var(--sunk);overflow:hidden}.ua .ab i{display:block;height:100%;border-radius:4px;background:var(--acc)}
.ua .am{text-align:right;font:600 var(--fz-s) var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap}
.ua .am small{margin-left:6px;font-weight:400;color:var(--mute)}
.ua .ax{grid-column:1/-1;font-size:var(--fz-xs);color:var(--mute)}
.ua table{width:100%;border-collapse:collapse;font-size:var(--fz-xs);white-space:nowrap}
.ua td{padding:3px 12px;color:var(--fg)}.ua td:first-child{padding-left:24px;color:var(--mute)}
.ua .num{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
.ua .tw{overflow-x:auto;padding-bottom:6px}
"""

CSS += layout.CSS + "".join(f'.ag[data-k="{k}"]{{-webkit-mask-image:url("{icon(k)}");mask-image:url("{icon(k)}")}}\n'
               for k in ("claude", "codex", "opencode", "pi", "agy"))


def tok(n):
    """token 数 -> 中文单位：<1 万原样带千分位；<1 亿用万；其余用亿。"""
    n = float(n or 0)
    if n < 1e4:
        return f"{n:,.0f}"
    if n < 1e8:
        return f"{n / 1e4:.1f}万" if n < 1e6 else f"{n / 1e4:,.0f}万"
    return f"{n / 1e8:.2f}亿"


def usd(c):
    return f"${c:,.2f}" if c >= 0.005 else ("$0" if c == 0 else "<$0.01")


def _when(ts):
    try:
        return datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return "—"


def _pct(a, b):
    return 100.0 * a / b if b else 0.0


def _bar(t, top):
    total = sum(t)
    segs = "".join(f'<i class="s-{c}" style="flex:{t[i]}" title="{lab} {tok(t[i])}"></i>' for c, i, lab in SEG if t[i])
    return f'<div class="ub"><span style="width:{max(0.6, _pct(total, top)):.1f}%">{segs}</span></div>'


def _models(e):
    rows = sorted(e["models"].items(), key=lambda kv: (-kv[1]["c"], -sum(kv[1]["t"])))
    body = "".join(
        f'<tr><td>{html.escape(n)}</td>' + "".join(f'<td class="num">{tok(m["t"][i])}</td>' for i in (3, 2, 0, 1))
        + f'<td class="num">{"未计价" if m["u"] else usd(m["c"])}</td></tr>' for n, m in rows)
    head = '<tr><th>模型</th><th class="num">重读缓存</th><th class="num">写入缓存</th><th class="num">输入</th><th class="num">输出</th><th class="num">估算</th></tr>'
    extra = [f"最后活动 {_when(e['last'])}"]
    if e["n"] > 1:
        extra.append(f"{e['n']} 个会话合计")
    if len(e["sids"]) == 1:
        extra.append(f"会话号 {html.escape(e['sids'][0])}")
    return f'<div class="ud"><div class="tw"><table>{head}{body}</table></div><p>{" · ".join(extra)}</p></div>'


def _hit(t):
    """缓存命中率 = 重读 /（重读 + 写缓存 + 输入）；分母 0 返回 None。"""
    den = t[3] + t[2] + t[0]
    return 100.0 * t[3] / den if den else None


def _ico(agent, cls="", style="", title=""):
    k = ICON_KEY.get(agent)
    if not k:
        return ""
    st = f' style="{style}"' if style else ""
    tt = f' title="{html.escape(title, quote=True)}"' if title else ""
    return f'<i class="{"ag " + cls if cls else "ag"}" data-k="{k}"{st}{tt}></i>'


def _chips(e):
    """多 agent 行：每个 agent 一块「图标 + 金额 · 占比%」，金额降序，第一块是主力。"""
    by = e["by"]
    if len(by) < 2:
        return ""
    base, tot = (e["c"], "c") if e["c"] else (sum(sum(b["t"]) for b in by), "t")
    out = []
    for n, b in enumerate(by):
        share = _pct(b["c"] if tot == "c" else sum(b["t"]), base)
        name = su.AGENTS.get(b["a"], b["a"] or "?")
        money = usd(b["c"]) if b["c"] else "未计价"
        tip = f"{name} · {money} · {tok(sum(b['t']))} token（输出 {tok(b['t'][1])}）"
        out.append(f'<span class="ac{" main" if n == 0 else ""}" title="{html.escape(tip, quote=True)}">'
                   f'{_ico(b["a"])}<span class="amt">{money} · </span>{share:.0f}%</span>')
    return f'<span class="ags">{"".join(out)}</span>'


def _row(i, e, top, total_c, peak_cost=None):
    t, total = e["t"], sum(e["t"])
    share = _pct(e["c"], total_c) if total_c else 0.0
    hit = _hit(t)
    tags = []
    hub = (f'<i class="tg hb {"p" if e["hub"] == "personal" else "w"}">{HUB[e["hub"]]}</i>' if e["hub"] in HUB
           else '<i class="tg hb" aria-hidden="true"></i>')   # 定宽一列：没分类的留空位，名字照样对齐
    stat = ""
    if e.get("proj"):
        tags.append(f'<i class="tg pj">{html.escape(e["proj"])}</i>')
    money = "未计价" if not e["c"] else usd(e["c"])
    meta = [f"{tok(total)} token"]
    low = hit is not None and hit < HIT_WARN and total >= HIT_BIG
    if hit is not None:
        meta.append(f'<span class="hit{" low" if low else ""}"' + (' title="缓存命中偏低，多花写缓存/输入的钱"' if low else "") + f'>缓存命中 {hit:.0f}%</span>')
    meta += [f"输出 {tok(t[1])}", _when(e["last"])]
    if e["n"] > 1:
        meta.append(f"{e['n']} 个会话")
    if e.get("est"):
        meta.append(f"按{html.escape(e['est'])}估")
    key = html.escape(str(e.get("key") or e["sids"][0]), quote=True)   # 线键/会话号，同名不同线不会联动展开
    lv = e.get("live")
    main = e["by"][0]["a"] if e.get("by") else ""
    ag_name = su.AGENTS.get(main, main or "?")
    if lv:   # 开着：彩色图标 + 状态字，点名字旁的「打开」跳会话页
        c = html.escape(lv["color"], quote=True)
        dot = _ico(main, "on", f"--c:{c}", f"{ag_name} · {lv['status']}") or f'<i class="sd on" style="--c:{c}" title="{html.escape(lv["status"])}"></i>'
        stat = f'<a class="ugo" style="--c:{c}" href="/s/{quote(lv["pane"], safe="")}">{html.escape(lv["status"] or "打开")} · 打开 ›</a>'
    elif lv == {}:
        dot = _ico(main, "off", "", f"{ag_name} · 已停") or '<i class="sd" title="已停"></i>'
        stat = '<i class="tg st">已停</i>'
    else:
        dot = _ico(main, "unk", "", ag_name)
    search = html.escape(f'{e["name"]} {e.get("proj") or ""}'.lower(), quote=True)
    label = {'antigravity': 'Antigravity', 'pi': 'DS · pi'}.get(main, ag_name)
    rate = '—' if hit is None else f'{hit:.0f}%'
    width = _pct(e['c'], peak_cost if peak_cost is not None else total_c)
    return (f'<details class="ur{" more" if i > FOLD else ""}" data-k="{key}" data-n="{search}">'
            f'<summary style="--agent:{layout.color(main)}"><span class="ui">{i}</span>'
            f'<span class="un">{hub}<b>{html.escape(e["name"])}</b></span>'
            f'<span class="u-agent"><i></i>{html.escape(label)}</span><span class="u-token">{tok(total)}</span>'
            f'<span class="u-hit{" low" if low else ""}">{rate}</span>'
            f'<span class="uc">{money}<span class="u-track"><i class="u-cost-bar" style="width:{width:.1f}%"></i></span></span>'
            f'<span class="u-share">{f"{share:.1f}%" if e["c"] else "—"}</span><span class="u-arrow">›</span></summary>'
            f'<div class="u-detail"><div class="u-context">{dot}{"".join(tags)}{_chips(e)}<span class="us">{stat}</span></div>'
            f'<span class="um">{" · ".join(f'<span class="mi">{item}</span>' for item in meta)}</span>{_bar(t, top)}'
            f'{layout.legend(SEG)}</div>{_models(e)}</details>')


def _tiles(tt, n_items, group):
    total = sum(tt["t"])
    hit = _hit(tt["t"])
    note = f"{tt['unpriced']} 个会话未计价" if tt["unpriced"] else "按 API 价折算"
    return ('<div class="ut">'
            f'<div><span>估算费用</span><b>{usd(tt["c"])}</b><small>{note}</small></div>'
            f'<div><span>Token 总量</span><b>{tok(total)}</b><small>输出 {tok(tt["t"][1])}</small></div>'
            f'<div title="越高越省，读进去的内容有多少走缓存"><span>缓存命中率</span><b>{"—" if hit is None else f"{hit:.0f}%"}</b></div>'
            f'<div><span>{"涉及的线" if group == "line" else "有消耗的会话"}</span><b>{n_items}</b><small>{f"共 {tt['n']} 个会话" if group == "line" else "子 agent 已计入父会话"}</small></div>'
            '</div>')


def _agents(picked, total_c):
    """「花费构成」：每个来源一行（金额、占比条、token、会话数），点开看各模型花了多少。"""
    items = su.by_agent(picked)
    top = max((e["c"] for e in items), default=0) or 1
    rows = []
    for e in items:
        name = html.escape(su.AGENTS.get(e["a"], e["a"] or "?"))
        money = usd(e["c"]) if e["c"] else "未计价"
        extra = [f"{tok(sum(e['t']))} token", f"{e['n']} 个会话"]
        if e["unpriced"] and e["c"]:
            extra.append(f"{e['unpriced']} 个未计价")
        if e.get("est"):
            extra.append(f"按{html.escape(e['est'])}估算")
        models = "".join(
            f'<tr><td>{html.escape(n)}</td><td class="num">{"未计价" if u and not c else usd(c)}</td>'
            f'<td class="num">{tok(sum(t))} token</td><td class="num">输出 {tok(t[1])}</td></tr>' for n, c, t, u in e["models"])
        rows.append(f'<details data-k="A:{html.escape(e["a"], quote=True)}"><summary><span class="an">{name}</span>'
                    f'<span class="ab"><i style="width:{max(0.8, _pct(e["c"], top)):.1f}%"></i></span>'
                    f'<span class="am">{money}<small>{_pct(e["c"], total_c):.1f}%</small></span>'
                    f'<span class="ax">{" · ".join(extra)}</span></summary>'
                    f'<div class="tw"><table>{models}</table></div></details>')
    return f'<div class="ua"><h3>花费构成 · 按来源</h3>{"".join(rows)}</div>'


def ranking(rng="latest", group="session", agent='', order='cost', hub='all'):
    """排行区（含合计卡片）；没有缓存给空状态，不编 0。"""
    rows, at = sd.load()
    days = dict((k, w) for k, _, w in RANGES).get(rng, 1)
    picked, start, end = su.window(rows, days)
    sources = {'': '全部 Agent', 'claude': 'Claude Code', 'codex': 'Codex', 'antigravity': 'Antigravity',
               'pi': 'DeepSeek · pi', 'opencode': 'OpenCode'}
    if agent in sources and agent:
        picked = [row for row in picked if row['a'] == agent]
    filters = ''
    for key, label, options, selected in [('agent', '筛选 Agent', sources, agent),
                                           ('order', '排序', {'cost': '费用 ↓', 'tokens': 'Token ↓'}, order)]:
        choices = ''.join(f'<option value="{value}"{" selected" if value == selected else ""}>{name}</option>'
                          for value, name in options.items())
        filters += f'<select data-filter="{key}" aria-label="{label}">{choices}</select>'
    seg = "".join(f'<button type="button" data-g="{k}" aria-pressed="{str(k == group).lower()}">{lab}</button>' for k, lab in GROUPS)
    bar = ''.join(f'<button type="button" data-r="{key}" aria-pressed="{str(key == rng).lower()}">{label}</button>'
                  for key, label, _ in RANGES)
    head = (f'<div class="uh"><b>消耗排行</b><span class="useg" role="group" aria-label="分组">{seg}</span>'
            f'{filters}<div class="cr-bar" role="group" aria-label="时间范围">{bar}</div></div>')
    hub = hub if hub in HUB else 'all'
    items = su.rank(picked, group) if picked else []
    comparison = layout.comparison(items, HUB, hub, usd)
    if not picked:
        msg = ("还没有按天的会话消耗数据：后台启动 1 分钟后开始统计，旧日子约 10 分钟回填完；可点「立即刷新」先算今天"
               if not rows else "这个范围内没有会话消耗")
        return head + comparison + f'<div class="ul"><div class="ue">{msg}</div></div>'
    if hub != 'all':
        items = [entry for entry in items if entry['hub'] == hub]
        selected = {sid for entry in items for sid in entry['sids']}
        picked = [row for row in picked if row['sid'] in selected]
    if order == 'tokens':
        items.sort(key=lambda entry: sum(entry['t']), reverse=True)
    tt = su.totals(picked)
    head += _tiles(tt, len(items), group) + comparison
    if not items:
        return head + f'<div class="ul"><div class="ue">{HUB[hub]}暂无消耗</div></div>'
    top = max(sum(e["t"]) for e in items) or 1
    shown = items[:LIMIT]
    peak_cost = max(entry['c'] for entry in items)
    body = "".join(_row(i, e, top, tt["c"], peak_cost) for i, e in enumerate(shown, 1))
    rest = items[LIMIT:]
    period = str(start) if start == end else f"{start} ~ {end}"
    foot_bits = [period, f"更新 {_when(at)}", "估算非实扣"]
    if tt['unpriced']:
        foot_bits.append(f"{tt['unpriced']} 个会话未计价")
    if sd.missing():
        foot_bits.append(f"更早的日子还在回填（缺 {len(sd.missing())} 天）")
    if rest:
        foot_bits.append(f"其余 {len(rest)} 项合计 {usd(sum(e['c'] for e in rest))}")
    more = f'<button type="button" class="umore">前 {FOLD} 项 · 显示全部 {len(shown)} 项 ↓</button>' if len(shown) > FOLD else ""
    return (head +
            f'<div class="ul{" fold" if len(shown) > FOLD else ""}">{layout.header(group, order)}{body}<div class="un0">没有匹配的会话</div>'
            f'<div class="uf"><span>{" · ".join(foot_bits)}</span>{more}</div></div>' + _agents(picked, tt['c']))


def panel(rng, group, daily_html, agent='', order='cost', hub='all'):
    rng = rng if rng in dict((k, 1) for k, _, _ in RANGES) else "latest"
    group = group if group in dict(GROUPS) else "session"
    return (f'<div class="uz" data-r="{rng}" data-g="{group}">'
            f'{ranking(rng, group, agent, order, hub)}{daily_html}</div>')
