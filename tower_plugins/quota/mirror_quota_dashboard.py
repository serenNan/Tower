"""额度圆环、可展开的号池与每日用量趋势。"""
from collections import defaultdict
from datetime import timedelta
from html import escape

from . import mirror_pool_forecast as pool, mirror_quota as quota, mirror_quota_usage_view as view

AGENTS = {'claude': ('Claude Code', '#9698fa'), 'codex': ('Codex', '#46b8a4'),
          'antigravity': ('Antigravity', '#e8ab64'), 'pi': ('DeepSeek · pi', '#78aae8'),
          'opencode': ('OpenCode', '#bc86cb')}


def _pct(value):
    return f'{round(value, 1):g}%' if pool.measured(value) else '—'


def _ring(used, elapsed):
    marker = '' if elapsed is None else f'<path d="M60 2v16" stroke="var(--fg)" stroke-width="2.5" transform="rotate({elapsed * 3.6} 60 60)"/>'
    arc = '' if not used else (f'<circle cx="60" cy="60" r="49" pathLength="100" stroke="var(--tone)" '
                               f'stroke-linecap="round" stroke-dasharray="{used} 100" transform="rotate(-90 60 60)"/>')
    return ('<div class="qd-ring"><svg viewBox="0 0 120 120" fill="none" stroke-width="9" aria-hidden="true">'
            f'<circle cx="60" cy="60" r="49" stroke="var(--line)"/>{arc}{marker}</svg>'
            f'<div><b>{_pct(used)}</b><small>{"已用" if used is not None else "未知"}</small></div></div>')


def _card(agent, title, used, reset, now, foot, stale, coverage=''):
    if not pool.measured(used):
        used = None
    elapsed = quota._elapsed(reset, now) if used is not None and not coverage and not stale else None
    balance = '暂未读到' if used is None else ('平均剩余 ' if coverage else '剩余 ') + _pct(100 - used)
    when = quota._when(reset, now) if reset else ''
    label = ('首次重置 ' if coverage else '重置 ') + when if when else ''
    action = ('<button type="button" id="qd-toggle" class="qd-toggle" aria-controls="qd-accounts" '
              'aria-expanded="false">账号明细</button>') if coverage else '7 天'
    notes = ''.join(f'<small>{text}</small>' for text in (coverage, label) if text)
    body = (f'<div class="qd-title"><b>{title}</b><small>{"旧数据 · " if stale else ""}{action}</small></div>'
            f'<div class="qd-meter">{_ring(used, elapsed)}<div><b>{balance}</b>{notes}</div></div>'
            f'<div class="qd-foot">{foot}</div>')
    return f'<article class="qd-card" style="--tone:{AGENTS[agent][1]}">{body}</article>'


def _pool_card(cur, now):
    if isinstance(cur, dict) and cur.get('disabled'):
        body = (f'<div class="qd-title"><b>Codex 号池</b><small>已停用</small></div>'
                f'<div class="qd-meter">{_ring(None, None)}<div><b>已停用</b>'
                f'<small>已关闭号池定时取数</small></div></div>'
                f'<div class="qd-foot">恢复：取消 TOWER_CODEX_POOL_SSH=off</div>')
        return f'<article class="qd-card" style="--tone:{AGENTS["codex"][1]}">{body}</article>'
    info = pool.summary(cur, now)
    data = cur.get('data') or {}
    details = []
    for row in data.get('accounts', []):
        if not isinstance(row, dict):
            continue
        name = escape(str(row.get('name', '—')))
        state = '使用中' if row.get('name') == data.get('current') else '备用'
        if not pool.eligible(row, now):
            state = '需重新登录' if row.get('relogin') else '未计入'
        reset = quota._when(row.get('reset_at'), now) or '未知'
        current = ' class="current"' if state == '使用中' else ''
        details.append(f'<div{current}><b>{name}</b> · {state}<small>已用 {_pct(row.get("used"))} · 重置 {reset}</small></div>')
    coverage = f'已计入 {info["count"]}/{info["total"]}' if info['total'] else '未读到号池状态'
    foot = info['balance']
    if info['prediction'] and info['count']:
        foot += f'<small>{info["prediction"]}</small>'
    card = _card('codex', 'Codex 号池', info['used'], info['reset'], now, foot, cur.get('stale'), coverage)
    accounts = ''.join(details) or '<small>暂无账号数据</small>'
    note = ' · '.join(filter(None, ['按账号等权估算，满号按同等额度折算', info['basis']])) if info['count'] else ''
    return card + f'<section class="qd-accounts" id="qd-accounts" hidden aria-label="Codex 号池账号明细">{accounts}<small>{note}</small></section>'


def _buddy_card(buddy, counts):
    count = counts.get('total')
    lapsed = sum((counts.get(region) or {}).get('lapsed') or 0 for region in ('domestic', 'intl'))
    all_out = bool(lapsed) and lapsed == count
    if all_out:
        buddy = {}  # 旧积分现在一分也用不了，不再摆着
    total, remaining = buddy.get('total'), buddy.get('remaining')
    used = None
    balance = ''
    if quota._valid(remaining):
        balance = f'{remaining:,.2f}'.rstrip('0').rstrip('.') + ' 积分'
        if quota._valid(total) and 0 <= remaining <= total and total > 0:
            used = 100 * (total - remaining) / total
            balance = f'{remaining:,.2f}'.rstrip('0').rstrip('.') + f' / {total:,} 积分'
    accounts = buddy.get('accounts') or []
    regions = []
    for provider, label in [('workbuddy', '国内'), ('workbuddy-ai', '国际')]:
        values = [row['remaining'] for row in accounts if row.get('provider') == provider and quota._valid(row.get('remaining'))]
        amount = f'{sum(values):,.2f}'.rstrip('0').rstrip('.') if values else '未知'
        regions.append(f'{label}余 {amount}')
    read = ''
    if accounts and lapsed and len(accounts) + lapsed == count:
        read = f'<small>算 {len(accounts)} 个号，{lapsed} 个掉登录</small>'
    elif accounts and isinstance(count, int) and len(accounts) != count:
        read = f'<small>读到 {len(accounts)} / {count} 个号额度{f"，{lapsed} 个掉登录" if lapsed else ""}</small>'
    elif accounts and not isinstance(count, int):
        read = f'<small>读到 {len(accounts)} 个号，总数未知</small>'
    headline = f'剩余 {_pct(100-used)}' if used is not None else ('剩余积分' if balance else f'{count} 个号都掉登录' if all_out else '暂未读到积分')
    foot = ' · '.join(regions) if accounts else '暂无逐号读数' if balance else ''
    footer = f'<div class="qd-foot">{foot}</div>' if foot else ''
    status = ('旧数据 · ' if buddy.get('stale') and remaining is not None else '') + 'WorkBuddy 账号'
    return (f'<article class="qd-card" style="--tone:{AGENTS["pi"][1]}"><div class="qd-title"><b>DeepSeek · pi</b><small><button type="button" class="qd-toggle" data-wl-book>{status}</button></small></div>'
            f'<div class="qd-meter">{_ring(used, None)}<div><b>{headline}</b>'
            f'<small>{balance}</small>{read}</div></div>{footer}</article>')


def cards(snap, now):
    claude = snap.get('claude') or {}
    agy = snap.get('agy') or {}
    groups = agy.get('groups') or {}
    gemini = groups.get('gemini') or {}
    weekly = gemini.get('weekly') or {}
    def consumed(cell):
        remaining = (cell or {}).get('remaining')
        return 100 - remaining if pool.measured(remaining) else None
    other = consumed((groups.get('claude_gpt') or {}).get('weekly'))
    gemini_short = consumed(gemini.get('five_hour'))
    short_reset = quota._when(claude.get('five_at'), now)
    short = f'5 小时已用 {_pct(claude.get("five"))}' + (f' · {short_reset} 重置' if short_reset else '')
    agent_cards = [_card('claude', 'Claude Code', claude.get('seven'), claude.get('seven_at'), now, short, claude.get('stale')),
                   _pool_card(snap.get('pool') or {}, now),
                   _card('antigravity', 'Antigravity · Gemini', consumed(weekly), weekly.get('resets_at'), now,
                         f'5 小时已用 {_pct(gemini_short)} · Claude / GPT 周已用 {_pct(other)}', agy.get('stale'))]
    official = snap.get('codex') or {}
    windows = ' · '.join(f'{escape(str(row.get("label", "")))}已用 {_pct(row.get("used"))}' for row in official.get('rows', []))
    buddy = snap.get('workbuddy') or {}
    counts = snap.get('wb_accounts') or {}
    agent_cards.append(_buddy_card(buddy, counts))
    return ('<div class="qd-title"><b>当前额度</b></div>'
            f'<div class="qd-grid">{"".join(agent_cards)}</div><div class="qd-strip">'
            f'<span><b>Codex 官方</b>　{windows or "暂未读到"}{" · 旧" if official.get("stale") else ""}</span>'
            '</div>')


def _bars(daily, start, end):
    peak = max((sum(values.values()) for values in daily.values()), default=0) or 1
    bars = []
    while start <= end:
        values = daily.get(start.isoformat(), {})
        total = sum(values.values())
        label = view.tok(total) if values else '—'
        parts, tip = [], []
        for agent, amount in sorted(values.items()):
            name, color = AGENTS.get(agent, (agent, '#9099ab'))
            tip.append(f'{escape(name)} {view.tok(amount)}')
            parts.append(f'<i style="height:{100 * amount / peak:.4f}%;background:{color}"></i>')
        bars.append(f'<div class="qd-day" title="{" · ".join(tip)}"><small>{label}</small>'
                    f'<div>{"".join(parts)}</div><small>{start:%m/%d}</small></div>')
        start += timedelta(days=1)
    return ''.join(bars)


def _top_sessions(rows):
    sessions = view.su.rank(rows)
    sessions.sort(key=lambda entry: sum(entry['t']), reverse=True)
    peak = sum(sessions[0]['t']) or 1
    parts = ['<b>会话 Token TOP 5</b>']
    for position, entry in enumerate(sessions[:5], 1):
        amount = sum(entry['t'])
        label = escape(entry['name'])
        parts.append(f'<button type="button" class="qd-session" data-session="{escape(entry["key"])}" '
                     f'title="查看排行：{label}"><span>{position}</span><span class="qd-name">{label}</span>'
                     f'<span class="qd-track"><i style="width:{100 * amount / peak:.3f}%"></i></span>'
                     f'<b>{view.tok(amount)}</b><span aria-hidden="true">›</span></button>')
    return ''.join(parts)


def _comparison(rows, day):
    pair = view.sd.comparable(rows, day)
    if not pair:
        return ''
    minute, nearest, current, previous = pair
    changes = []
    for label, amount, base in zip(('Token', '费用'), current, previous):
        if not base or amount is None:
            continue
        delta = (amount / base - 1) * 100
        tone = 'more' if delta > 0 else 'less' if delta < 0 else 'same'
        sign = '+' if delta > 0 else '−' if delta < 0 else ''
        magnitude = f'{abs(delta):.0f}'
        if 0 < abs(delta) < 0.5:
            sign, magnitude = ('增幅' if delta > 0 else '降幅'), '&lt;1'
        changes.append(f'<span class="{tone}">{label} {sign}{magnitude}%</span>')
    title = f'当日截至 {minute//60:02}:{minute%60:02}，昨日截至 {nearest//60:02}:{nearest%60:02}'
    approx = '≈' if minute != nearest else ''
    return f'<span class="qd-delta" title="{title}">{approx}较昨日同期{"".join(changes)}</span>'


def trend(rng):
    rows, _ = view.sd.load()
    ranges = {key: days for key, _, days in view.RANGES}
    if rng not in ranges:
        rng = 'latest'
    days = ranges[rng]
    picked, start, end = view.su.window(rows, days)
    if not picked:
        return '<p>暂无每日用量数据</p>'
    if days:
        start = end - timedelta(days=days - 1)
    daily, amounts = defaultdict(lambda: defaultdict(int)), defaultdict(int)
    for row in picked:
        amount = sum(row['t'])
        daily[row['day']][row['a']] += amount
        amounts[row['a']] += amount
    totals = view.su.totals(picked)
    total = sum(totals['t'])
    hit = view._hit(totals['t'])
    single = rng == 'latest'
    secondary = ('消耗会话', totals['n']) if single else ('日均 Token · 有记录日', view.tok(total / len(daily)))
    metrics = [('Token 总量', view.tok(total)), secondary,
               ('估算费用 · 非实扣', view.usd(totals['c'])), ('缓存命中率', '—' if hit is None else f'{hit:.0f}%')]
    tiles = ''.join(f'<div><span>{name}</span><b>{value}</b></div>' for name, value in metrics)
    shares = []
    for agent, amount in sorted(amounts.items(), key=lambda pair: -pair[1]):
        name, color = AGENTS.get(agent, (agent, '#9099ab'))
        pct = amount * 100 / (total or 1)
        shares.append(f'<div class="qd-title"><span>{escape(name)}</span><small>{view.tok(amount)} · {pct:.1f}%</small></div>'
                      f'<div class="qd-track"><i style="width:{pct:.3f}%;background:{color}"></i></div>')
    buttons = ''.join(f'<button data-range="{key}" aria-pressed="{str(key == rng).lower()}">{label}</button>'
                      for key, label, _ in view.RANGES)
    period = f'{start:%m/%d}' if start == end else f'{start:%m/%d} — {end:%m/%d}'
    warning = f'<small>{totals["unpriced"]} 个会话未计价</small>' if totals['unpriced'] else ''
    main_chart = _top_sessions(picked) if single else f'<b>每日用量</b><div class="qd-bars">{_bars(daily, start, end)}</div>'
    comparison = _comparison(rows, end) if single else ''
    return (f'<div class="qd-title"><b>{"当日用量" if single else "用量趋势"}</b><small>{period}{comparison}</small>'
            f'<div class="cr-bar">{buttons}</div></div><div class="ut">{tiles}</div>'
            f'<div class="qd-charts{" qd-single" if single else ""}"><article class="qd-card">{main_chart}</article>'
            f'<article class="qd-card"><b>Agent Token 占比</b>{"".join(shares)}</article></div>{warning}')
