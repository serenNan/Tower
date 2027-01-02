"""消耗排行的列标题和响应式布局。"""


def color(source):
    return {'claude': '#9794ff', 'codex': '#53bca7', 'antigravity': '#e6a752',
            'pi': '#70a8ed', 'opencode': '#d288bc'}.get(source, 'var(--mute)')


def legend(segments):
    return '<div class="ulg">' + ''.join(
        f'<span><i class="s-{key}"></i>{label}</span>' for key, _, label in segments) + '</div>'


def comparison(items, hubs, selected, usd):
    costs = dict.fromkeys(hubs, 0.0)
    for entry in items:
        key = entry['hub'] if entry['hub'] in hubs else 'other'
        costs[key] = costs.get(key, 0.0) + entry['c']
    total = sum(costs.values())
    buttons = ''.join(f'<button type="button" data-hub="{key}" aria-pressed="{str(key == selected).lower()}">{label}</button>'
                      for key, label in {'all': '全部', **hubs}.items())
    labels, bars = [], []
    for key, cost in costs.items():
        percent = 100 * cost / total if total else 0
        share = f'{percent:.1f}%' if total else '—'
        labels.append(f'<span class="uh-{key}">{hubs.get(key, "未分类")} {share}{f" <b>{usd(cost)}</b>" if total else ""}</span>')
        bars.append(f'<i class="uh-{key}" style="width:{percent:.6f}%"></i>')
    caption = '整体估算费用占比' if total else '暂无可计价消耗'
    return (f'<div class="u-split"><div class="u-switch" role="group" aria-label="筛选分类">{buttons}</div>'
            f'<div class="u-breakdown"><div class="u-labels"><div>{caption}</div>{"".join(labels)}</div>'
            f'<div class="u-stack" aria-hidden="true">{"".join(bars)}</div></div></div>')


def header(group, order):
    unit = '任务线' if group == 'line' else '会话'
    metric = 'Token' if order == 'tokens' else '估算费用'

    def sort(key, label):
        active = label == metric
        return (f'<button type="button" data-sort="{key}" aria-pressed="{str(active).lower()}">'
                f'{label} {"↓" if active else "↕"}</button>')

    return (f'<div class="u-tools"><b>{unit}明细</b>'
            f'<input class="uq" type="search" placeholder="搜索{unit}或项目" aria-label="搜索{unit}或项目" enterkeyhint="search"></div>'
            f'<div class="u-head"><span>#</span><span>分类</span><span>{unit}名称</span><span>主力 Agent</span>'
            f'{sort("tokens", "Token")}<span>缓存命中</span>{sort("cost", "估算费用")}<span>占比</span></div>')


CSS = """
.u-split,.u-labels,.u-switch,.u-stack{display:flex;align-items:center}.u-split{gap:16px 28px;flex-wrap:wrap;margin:0 0 18px;padding:0 4px}
.u-switch{padding:4px;background:var(--sunk);border:1px solid var(--line);border-radius:10px}
.u-switch button{flex:1;white-space:nowrap;font:inherit;font-size:var(--fz-s);font-weight:600;color:var(--mute);border:0;background:none;border-radius:7px;min-height:36px;padding:0 16px;cursor:pointer}
.u-switch button[aria-pressed=true]{background:color-mix(in srgb,#9894ff 19%,var(--card));color:var(--fg)}
.u-breakdown{flex:1 1 480px;min-width:0}.u-labels{flex-wrap:wrap;gap:6px 18px;font-size:var(--fz-s);color:var(--mute);font-variant-numeric:tabular-nums}
.uh-personal{--tone:#e6a752}.uh-work{--tone:#55bcd9}.uh-other{--tone:var(--faint)}
.u-labels span{white-space:nowrap;color:var(--fg)}.u-labels b{color:var(--mute);font-weight:400}.u-labels span:before{content:'';display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:var(--tone)}
.u-stack{margin-top:8px;border-radius:6px;background:var(--sunk);overflow:hidden}.u-stack i{height:7px;background:var(--tone)}
@media(max-width:640px){.u-switch{width:100%}.u-switch button{min-height:40px;padding:0 6px}.u-split{gap:10px;margin-bottom:14px}.u-labels{gap:5px 4px;justify-content:space-between;font-size:var(--fz-xs)}.u-labels div{width:100%}.u-labels b{display:block;padding-left:14px}}
.uz .uh{gap:12px;margin:16px 0}.uz .uh>b{font-size:var(--fz-t)}.uz .uh select[data-filter=agent]{margin-left:auto}
.qp .uz .uh .cr-bar,.uz .useg{display:flex;gap:2px;background:var(--sunk);border:1px solid var(--line);border-radius:10px;padding:4px;margin:0}
.qp .uz .uh .cr-bar button,.uz .useg button{background:none;border:0;color:var(--mute);border-radius:7px;min-height:34px;font-size:var(--fz-s);padding:0 12px}
.qp .uz .uh button[aria-pressed=true]{background:color-mix(in srgb,#9894ff 19%,var(--card));color:var(--fg)}
.qp .uz .ut{gap:0;padding:18px 0;background:var(--card);border:1px solid var(--line);border-radius:15px;margin:0 0 20px}
.qp .uz .ut div{border:0;border-radius:0;padding:0 24px}.qp .uz .ut div+div{border-left:1px solid var(--line)}
.uz .ut span{font-size:var(--fz-s);margin-bottom:5px}.uz .ut small,.uz [data-filter=order]{display:none}
.uz .ul{border-radius:15px;margin-bottom:18px}.u-tools,.u-context{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.u-tools{padding:18px 24px}.u-tools span,.u-head,.u-share{color:var(--mute);font-size:var(--fz-s)}
.u-tools .uq{min-width:0;max-width:270px;border-radius:9px;min-height:40px;background:var(--sunk)}
.qp .uz .u-head,.qp .uz .ur>summary{display:grid;align-items:center;grid-template-columns:38px 65px minmax(0,1fr) 135px 100px 100px 144px 78px 18px;grid-template-areas:'i h n a t k c p x';gap:12px;padding:14px 24px;text-align:right;font-variant-numeric:tabular-nums}
.qp .uz .u-head{grid-template-areas:none;border-bottom:1px solid var(--line);padding-block:10px}
.u-head>:nth-child(-n+4){text-align:left}.u-head button{font:inherit;background:none;border:0;color:inherit;cursor:pointer;padding:0;text-align:right;min-height:30px}
.u-head button:hover,.u-head button[aria-pressed=true]{color:var(--fg)}
.qp .uz .ur>summary{min-height:70px;font-size:var(--fz-s)}.uz .ui{align-self:center;text-align:left;padding:0;color:var(--mute)}
.uz .ur .un{display:contents}.uz .un .hb{grid-area:h;justify-self:start;border-radius:6px;padding:2px;width:3em}
.uz .un b{grid-area:n;text-align:left;min-width:0}.u-agent{grid-area:a;text-align:left;display:flex;gap:8px;align-items:center}
.u-agent i{width:9px;height:9px;border-radius:50%;background:var(--agent)}.u-token{grid-area:t}.u-hit{grid-area:k;color:light-dark(#087566,#65d8c3)}.u-hit.low{color:var(--wait)}
.uz .uc{font-family:inherit;font-weight:650}.u-track,.u-cost-bar{display:block;height:5px;border-radius:4px}.u-track{margin-top:8px;background:var(--line)}.u-cost-bar{background:var(--agent)}
.u-share{grid-area:p}.u-arrow{grid-area:x;font-size:1.3em;color:var(--mute);text-align:center}.ur[open] .u-arrow{transform:rotate(90deg)}
.u-detail{padding:12px 24px 0 48px}.u-context .us{margin-left:auto}.u-detail .um{display:block;white-space:normal;margin:8px 0}.u-detail .ub{margin-bottom:6px}.uz .uf{padding:12px 20px;flex-wrap:wrap}.uz .ud p{overflow-wrap:anywhere}
@media(max-width:1150px){.qp .uz .u-head,.qp .uz .ur>summary{grid-template-columns:24px 44px minmax(0,1fr) 110px 84px 80px 106px 56px 14px;gap:8px;padding-inline:12px}}
@media(max-width:900px){.qp .uz .u-head{display:none}.uz [data-filter=order]{display:block}.uz .uh{gap:8px}.uz .uh .cr-bar{width:100%}.uz .uh .cr-bar button{flex:1;white-space:nowrap}
.qp .uz .ur>summary{grid-template-columns:20px 42px minmax(0,1fr) auto;grid-template-areas:'i h n c' 'i a a p' 'i t k k';gap:6px 8px;min-height:88px;text-align:left}
.uz .ur .un b{white-space:normal;overflow-wrap:anywhere}.u-share{text-align:right}.u-arrow{display:none}.u-agent,.u-share,.u-token,.u-hit{font-size:var(--fz-xs)}
.u-token{grid-column:2/4;color:var(--mute)}.u-token:after{content:' Token'}.u-hit{grid-column:4;text-align:right}.u-hit:before{content:'命中 '}.u-detail,.uz .ud{padding-inline:12px}.u-tools{padding:12px}.qp .uz .ut div{padding:0 12px}}
@media(max-width:640px){.uz .uh select[data-filter=agent]{margin-left:0}.uz .uh select{flex:1}.uz .uh .useg{margin-left:auto}.qp .uz .uh .cr-bar button,.uz .useg button{padding:0 6px;min-height:38px;font-size:var(--fz-xs)}
.qp .uz .ut{padding:12px 0;row-gap:14px;margin-bottom:12px}.qp .uz .ut div:nth-child(3){border-left:none}.uz .ut span{font-size:var(--fz-xs)}.u-tools .uq{flex-basis:100%;max-width:none}.uz .uf{padding:10px}.uz .uf button{width:100%;min-height:40px}}
"""
