"""mirror_quota_codex.py — Codex 卡的「重置卡」行。

数据来自 mirror_magpie_accounts.codex_resets（只读 Magpie 缓存），这里只负责渲染：
- 有卡：按号写可用张数、最早的到期时间，已过期的单独计数，不当可用；
- 无卡：`resets.count == 0` 才是「0 张」；
- 未知：缺 resets / 读失败 / 张数非法，写「重置卡未知」，不写 0；
- 读数太旧（超过 STALE 秒）：明确写「读数过期」，不当成实时可用数量。

本模块不取数、不请求供应商、不写文件。
"""
import tower_plugins.quota.mirror_quota as mirror_quota

STALE = 6 * 3600      # 重置卡读数的可接受时延；Magpie 只在额度刷新时更新它


def _mask(name):
    """账号名脱敏：留头三尾四，中间打星；不把账号原文写进卡片。"""
    text = str(name or "")
    if len(text) <= 7:
        return text[:1] + "***" if text else ""
    return text[:3] + "***" + text[-4:]


def _age_text(read, now):
    """`_ago` 自带「前」，直接拼「读数」。"""
    return f"{mirror_quota._ago(now - read)}读数" if read else ""


def _live_text(r, now):
    """有卡时的正文：可用张数 + 最早到期 + 过期张数。"""
    live = r.get("available")
    if live is None:      # 张数已知但到期未知 -> 可用未知
        text = f"重置卡 {int(r['count'])} 张 · 到期未知"
    else:
        text = f"重置卡 {int(live)} 张"
        at = mirror_quota._when(r.get("until"), now) if r.get("until") else ""
        text += (f" · {at} 到期") if at else " · 到期未知"
    if r.get("expired"):
        text += f" · {int(r['expired'])} 张已过期"
    return text


def _row(r, now, many):
    """一个账号一行：未知 / 0 张 / 有卡，读数过旧时降级为「读数过期」并附上次值。"""
    known = bool(r.get("known")) and r.get("count") is not None
    if not known:
        text = "重置卡未知"
    else:
        text = "重置卡 0 张" if r.get("count") == 0 else _live_text(r, now)
    read = mirror_quota._valid(r.get("read_at_ts")) and r["read_at_ts"] or None
    if read and now - read > STALE:
        if known:   # 有旧值：降级成「读数过期」并附上次数量，不当实时可用
            text = f"重置卡读数过期（上次{text[3:]}）"
        else:       # 本来就没读到：仍是未知，只补一句读数过期
            text = "重置卡未知 · 读数过期"
    elif read:
        text += " · " + _age_text(read, now)
    who = _mask(r.get("account"))
    if many and who:
        text = f"{who} {text}"
    return f'<span class="qv wa">{mirror_quota._esc(text)}</span>'


def rows(resets, now):
    """Codex 卡里的重置卡行；resets 为 None（读不到来源）也给出「重置卡未知」一行。"""
    items = [r for r in (resets or []) if isinstance(r, dict)]
    if not items:
        return ['<span class="qv wa">重置卡未知</span>']
    return [_row(r, now, len(items) > 1) for r in items]
