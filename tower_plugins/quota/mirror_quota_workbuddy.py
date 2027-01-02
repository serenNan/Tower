"""mirror_quota_workbuddy.py — 额度页 WorkBuddy 卡：每号进度条、已用%、剩余/总量、重置与到期、国内/国际、过期提示。

只做渲染，不取数：额度来自 mirror_workbuddy_quota（上游合计+accounts），账号总数/启用数来自
mirror_magpie_accounts.accounts。两个来源互相独立：额度读到几行不等于账号总数，账号清单读不到就写「未知」，
不写 0、不拿额度行数顶替；进度条只在有可靠比例时给宽度，数值缺失渲染空条并标注未知。
样式沿用 mirror_quota.CSS 的既有令牌，不新增样式体系。
"""
import html

import tower_plugins.quota.mirror_quota as mirror_quota  # 只为复用 _card/_when/_ago/_valid/CSS；不在此处取数

MODES = {"workbuddy": "国内", "workbuddy-ai": "国际"}
REASON = {"unknown": None, "ambiguous": "数据有歧义", "parse_failed": "数据格式异常"}


def _esc(s):
    return html.escape(str(s))


def _pct(used, total):
    """(已用%, 是否可靠)。比例只能由 used/total 算：单位是积分，总额度缺失时
    used 就是积分而不是百分数，不能当 50% 用。拿不到总额度一律给未知。"""
    if mirror_quota._valid(total) and total > 0 and mirror_quota._valid(used) and 0 <= used <= total:
        return 100.0 * used / total, True
    return None, False


def _round1(p):
    """百分比最多一位小数，去掉多余的 .0。"""
    v = round(float(p), 1)
    return f"{v:.0f}" if v == int(v) else f"{v:g}"


def _bar(p, ok):
    """进度条：可靠比例给宽度并分色；不可靠给空条 + 未知，不写 0%。"""
    if not ok or p is None:
        return '<i class="wb-b" title="比例未知"></i>'
    cls = mirror_quota._cls(p)
    return f'<i class="wb-b" title="{_round1(p)}%"><u class="{cls}" style="width:{_round1(max(0.0, min(100.0, p)))}%"></u></i>'


def _num(v):
    return f"{v:g}" if mirror_quota._valid(v) else "?"


def _counts(acct):
    """「共 N 个号 · 启用 M 个」+ 国内/国际分项；读不到写未知，不写 0。"""
    if not isinstance(acct, dict) or acct.get("total") is None:
        return '<span class="wb-c"><b>账号数未知</b></span>'
    total, enabled = acct.get("total"), acct.get("enabled")
    head = f'<b>共 {int(total)} 个号</b>' + ("" if enabled is None else f" · 启用 {int(enabled)} 个")
    parts = [head]
    for key, label in (("domestic", "国内"), ("intl", "国际")):
        b = acct.get(key) or {}
        if b.get("total") is None:
            parts.append(f"{label} 未知")
            continue
        seg = f"{label} {int(b['total'])}"
        if b.get("enabled") is not None:
            seg += f" · {int(b['enabled'])} 启用"
        if b.get("lapsed"):
            seg += f" · {int(b['lapsed'])} 需重登"
        parts.append(seg)
    return '<span class="wb-c">' + " · ".join(parts) + "</span>"


def _row(a, i, now, notes=()):
    """单个账号一行：序号兜底名称（写了备注的带上）、国内/国际、进度条、已用%、剩余/总量、重置与到期。"""
    name = (a.get("account") or "").strip()
    label = _esc(name) if name else f"号 #{i}"
    if name in notes:
        label += f"（{_esc(notes[name])}）"
    mode = MODES.get(a.get("provider")) or ""
    total, remaining, used = a.get("total"), a.get("remaining"), a.get("used")
    p, ok = _pct(used, total)
    if ok:
        usage = f"已用 {_round1(p)}%"
    elif mirror_quota._valid(used) and used >= 0:
        usage = f"已用 {used:g}（总量未知）"   # 单位是积分，不能当百分比
    else:
        usage = "用量未知"
    total_txt = _num(total) if mirror_quota._valid(total) and total > 0 else "?"
    tail = []
    if a.get("reset_at"):
        tail.append("重置 " + (mirror_quota._when(a["reset_at"], now) or "—"))
    if a.get("expires_at"):
        tail.append("到期 " + (mirror_quota._when(a["expires_at"], now) or "—"))
    if mirror_quota._valid(a.get("expiring_credits")) and a["expiring_credits"] > 0:
        tail.append(f"{a['expiring_credits']:g} 将到期")
    out = ['<div class="wb-r">', f'<span class="wb-n">{label}</span>']
    out.append(f'<span class="wb-m">{mode or "—"}</span>')
    out.append(_bar(p, ok))
    out.append(f'<span class="wb-u">{usage}</span>')
    out.append(f'<span class="wb-v" title="剩余/总量">{_num(remaining)}/{total_txt}</span>')
    dates = "".join(f"<span>{_esc(t)}</span>" for t in tail) or "—"
    out.append(f'<span class="wb-t">{dates}</span>')
    out.append("</div>")
    return "".join(out)


def _state_bits(q, acct, now):
    """卡片副行：状态、单位、读取时间、整体重置/到期、失败原因、过期提示。"""
    stale = bool(q.get("stale"))
    available, remaining = q.get("available"), q.get("remaining")
    zero = mirror_quota._valid(remaining) and remaining <= 0
    bits = ["未知" if available is None else "暂不可用" if stale or available is not True else
            "已用完" if zero else "可用"]
    if q.get("unit"):
        bits.append(_esc(q["unit"]))
    if q.get("read_at"):
        bits.append("读取 " + (mirror_quota._when(q["read_at"], now) or "—"))
    elif available is not None and mirror_quota._valid(q.get("age")):
        bits.append("读取 " + mirror_quota._ago(q["age"]))
    if q.get("reset_at"):
        bits.append("重置 " + (mirror_quota._when(q["reset_at"], now) or "—"))
    if q.get("expires_at"):
        bits.append("到期 " + (mirror_quota._when(q["expires_at"], now) or "—"))
    expiring = q.get("expiring_credits")
    if mirror_quota._valid(expiring) and expiring > 0:
        bits.append(f"{expiring:g} {_esc(q.get('unit') or 'credits')} 将到期")
    reason = q.get("reason")
    if reason in (None, "ok"):
        text = None
    else:   # 已知枚举按表翻译，未知枚举沿用「暂不可用」，绝不把原始值写进页面
        text = REASON.get(reason, "暂不可用")
    if text:
        bits.append(text)
    elif stale and available is not None:
        bits.append("数据可能已过期")
    return bits


def notes():
    """用户写的备注；对应插件没装或关掉时没有。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    return plugins.ask("quota.account_notes", default={}, safe=True)


def card(q, acct, now):
    """WorkBuddy 卡 HTML。q 为 mirror_workbuddy_quota.current()，acct 为 mirror_magpie_accounts.accounts()。"""
    rows = [a for a in (q.get("accounts") or []) if isinstance(a, dict)]
    stale = bool(q.get("stale"))
    total = (acct or {}).get("total") if isinstance(acct, dict) else None
    read = len(rows)
    name = "WorkBuddy"
    if read > 1:
        name += f" · {read} 个号已读"
    body = [_counts(acct)]
    if mirror_quota._valid(q.get("remaining")) or read:
        body.append(f'<span class="wb-s"><b class="{"" if stale else "r" if (mirror_quota._valid(q.get("remaining")) and q["remaining"] <= 0) else "g"}">'
                    f'{_esc(q.get("value") or "—")}</b></span>')
    if read:
        if mirror_quota._valid(total) and read < total:
            body.append(f'<span class="wb-p">{read}/{int(total)} 个号读到额度</span>')
        said = notes()
        body.extend(_row(a, i + 1, now, said) for i, a in enumerate(rows))
    elif not mirror_quota._valid(q.get("remaining")):
        body.append('<span class="wb-s">额度未知</span>')
    sub = " · ".join(_state_bits(q, acct, now))
    return mirror_quota._card(name, ['<div class="wb-list">' + "".join(body) + "</div>"], sub or "—", stale)
