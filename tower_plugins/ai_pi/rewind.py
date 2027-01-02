"""rewind.py — 终端 pi（1.5.2）的 rewind：走它自己的 /tree 面板，只做流程编排。

实测（/tmp/rewind-probe/samples/pi-*.txt）：本适配**显式走 `/tree` 命令**（pi 另有双击 esc 的
doubleEscapeAction，默认就是 tree，但受用户 settings 影响，不依赖它）。打开是全屏 Session Tree，
节点 user/assistant 混排，光标行 `› `，行尾 `(4/7)`，`Type to search:` 可过滤。
确认是**两步**：节点 Enter -> `Summarize branch?` -> 确认 `No summary` 被选中再 Enter ->
`Navigated to selected point`，composer 预填该条 user 原文（不自动发送）。
回退不改写文件，旧节点仍在 jsonl；未发新消息时文件不变、leaf 只在进程内存里。当前叶一律用
/tree 屏上光标在全树里唯一匹配来确认；匹配不上（重复文本、终端里原生回退过）就 409，绝不猜索引。

接口对齐 codex 适配器：open_menu/pick/cancel -> (HTTP 状态, JSON 字符串)，key 是 jsonl 条目 id。
history(pane) 给 adapters 用（不读屏）；解析在 rewind_screen / rewind_history。
"""
import json
import time

import tower_plugins.ai_pi.rewind_history as pi_history
import tower_plugins.ai_pi.rewind_screen as ps
import tower_app.features.web.chat.mirror_draft as mirror_draft

MAX_MOVES = 64
NO_SUMMARY, NAVIGATED = ps.NO_SUMMARY, ps.NAVIGATED


def _busy(pane):
    if pane.get("status") in ("在跑", "等确认"):
        return 409, "会话在跑或在等确认，先停下再打开回退"
    return None


def _wait(pid, pred, tries=6):
    return ps.wait_on(pid, pred, tries)


def _branch(rows, pane):
    """屏上光标 -> 当前分支条目链；对不上返回 (None, 原因)。光标行必须唯一匹配全树某条记录。"""
    if not rows:
        return None, "没认出 pi 的 Session Tree 面板"
    i = ps.cursor(rows)
    if i is None:
        return None, "树里没看到光标所在行"
    data = pi_history.load(pane)
    if not data:
        return None, "没读到 pi 会话记录"
    entries = data[0]
    hit = pi_history.match(rows[i]["text"], entries)
    if hit is None:
        return None, "树里的光标对不上当前会话记录（重复文本或在终端回退过），不敢猜，请重新打开回退"
    return pi_history.chain(entries, hit["id"]), None


def _items(rows, chain):
    out = []
    for row, e in zip(rows, ps.map_rows(rows, chain)):
        if e is not None and pi_history.is_user(e):
            out.append({"i": len(out), "id": e["id"], "text": pi_history.display(e), "sel": bool(row["sel"]), "cur": False})
    return out


def history(pane):
    """当前分支上的用户消息（不读屏，用 jsonl + 我方确认过的 leaf 缓存）。"""
    return pi_history.history(pane)


def open_menu(pane):
    bad = _busy(pane)
    if bad:
        return bad
    pid = pane["id"]
    with mirror_draft.pane_lock(pid):
        screen = ps.read(pid)
        if screen is None:
            return 409, "读不到终端，无法确认 pi 的输入框状态"
        if not ps.browsing(screen):
            if ps.composer(screen):
                return 409, "pi 输入框里有草稿，/tree 会拼在后面；先清空输入框再打开回退"
            if ps.slug_seen(screen):
                ps.keys(pid, "esc")  # 残留的 slash 补全先关掉，免得 enter 选错
            if not ps.type_text(pid, "/tree"):
                return 502, "发送失败"
            ps.keys(pid, "enter")
            screen = _wait(pid, ps.browsing, 4)
            if not screen and ps.slug_seen(ps.read(pid)):
                ps.keys(pid, "enter")  # slash 补全里再确认一次
                screen = _wait(pid, ps.browsing, 4)
            if not screen:
                return 409, "没打开 pi 的 Session Tree（/tree），请到终端处理"
        rows = ps.rows(screen)
        chain, why = _branch(rows, pane)
        if chain is None:
            return 409, why
        items = _items(rows, chain)
        if not items:
            return 409, "树里没有可回退的用户消息"
        more = ps.total(screen) > len(rows)
        return 200, json.dumps({"level": "list", "kind": "pi", "structured": True, "items": items,
                                "up": more, "down": more})


def pick(pane, key):
    if not isinstance(key, str) or not key:
        return 400, "bad request"
    bad = _busy(pane)
    if bad:
        return bad
    pid = pane["id"]
    with mirror_draft.pane_lock(pid):
        rows = ps.rows(ps.read(pid))  # 一张屏同时判「面板开着」和取可见行，不重复读
        if not rows:
            return 409, "Session Tree 已经不在屏幕上了，请重新打开回退"
        data = pi_history.load(pane)
        if not data:
            return 409, "没读到 pi 会话记录"
        target = data[1].get(key)
        if target is None or not pi_history.is_user(target):
            return 409, "这条消息已不在 pi 会话记录里，请重新打开回退"
        chain, why = _branch(rows, pane)
        if chain is None:
            return 409, why
        if not any(e.get("id") == target["id"] for e in chain):
            # 目标已不在当前分支上（终端里原生回退过、或换过叶）：连搜索词都不打，直接收手
            return 409, "这条消息不在当前分支上（可能已在终端里回退过），不敢猜，请重新打开回退"
        shown = _target_shown(target)
        if not shown:
            return 409, "认不出这条消息在树里该长什么样，请到终端处理"
        why = _move_to(pid, shown)
        if why:
            # 屏外：用 pi 原生的 `Type to search:` 筛一遍再定位（和自造分页无关，过滤由 pi 自己做）
            why2 = _search_to(pid, target, shown)
            if why2:
                _back_out(pid)  # 先清搜索词再退（见 ps.leave）
                return 409, why2
        return _confirm(pane, target, shown)


def _target_shown(target):
    """目标那一条在树屏上该长的样子；认不出形状返回 None。"""
    return pi_history.row_text(target) if pi_history.is_user(target) else None


def _move_to(pid, want_shown):
    """当前屏上按目标身份逐格移光标；不在这一屏就给原因（不翻页，不猜）。见 ps.move_to。"""
    return ps.move_to(pid, want_shown)


def _search_to(pid, target, shown):
    """屏外目标：把原文当搜索词交给 pi 原生筛选，再由 pi 自己过滤，回来按完整文本复核唯一身份。

    只做「输入搜索词 + 核对」，**搜索阶段绝不 Enter**（树里 Enter 就是选中/回退）。
    判据一律「光标行文本 == 目标身份」且「屏上恰好一条 == 目标身份」，不拿可见索引猜。
    任何一步对不上都返回中文原因，由调用方清搜索态并 409。
    """
    q = pi_history.query(target)
    if not q:
        return "认不出这条消息的可搜文本，没有定位，请到终端用 /tree 处理"
    why = ps.type_search(pid, q)
    if why:
        return why
    rows = ps.rows(ps.read(pid))
    if not rows:
        ps.drop_search(pid, forced=True)
        return "筛完树里一条都没有，这条消息可能不在当前分支上"
    hits = [r for r in rows if r["text"] == shown]
    if not hits:
        ps.drop_search(pid, forced=True)
        return "搜索没有筛出这条消息，没有定位，请到终端用 /tree 处理"
    if len(hits) > 1:
        ps.drop_search(pid, forced=True)
        return "搜索后仍有多条同样的消息，分不清是哪条，没有定位，请到终端用 /tree 处理"
    return ps.move_to(pid, shown)


def _on_target(pid, shown):
    return ps.on_row(pid, shown)


def _confirm(pane, target, shown):
    """两步确认：Enter 出框 -> 见到 No summary 被选中 -> Enter -> 等 Navigated。任一步对不上就收手。"""
    pid = pane["id"]
    why = _on_target(pid, shown)
    if why:
        _back_out(pid)
        return 409, why
    if not ps.keys(pid, "enter"):
        return 502, "发送失败"
    if not _wait(pid, lambda s: ps.summary_box(s) is not None, 4):
        return 409, "没出现 Summarize branch? 确认框，没有继续，请到终端核对"
    if not _no_summary(pid):
        ps.keys(pid, "esc")
        return 409, "No summary 没被选中，已取消，请到终端处理"
    if not ps.keys(pid, "enter"):
        return 502, "发送失败"
    done = _wait(pid, lambda s: NAVIGATED in (s or ""), 8)
    if not done:
        return 409, "没看到回退确认（Navigated to selected point），请到终端核对"
    pi_history.remember(pane, target.get("parentId"))
    text = ps.composer(done) or pi_history.text(target)  # pi 自己把原文预填进输入框，不发送
    # 登记这份预填的归属：只有它能让发送侧放心清空；来源不明的终端草稿仍然拦住。
    if text:
        mirror_draft.mark_typed(pid, text, pane)
    return 200, json.dumps({"done": True, "text": text, "id": target["id"], "label": NO_SUMMARY})


def _no_summary(pid):
    """确认 `→ No summary` 被选中；没选就上下键挪，每步读屏，挪不动返回 False。"""
    for _ in range(3):
        box = ps.summary_box(ps.read(pid))
        if not box:
            return False
        if any(o["sel"] and o["t"] == NO_SUMMARY for o in box["opts"]):
            return True
        i = next((n for n, o in enumerate(box["opts"]) if o["t"] == NO_SUMMARY), None)
        j = next((n for n, o in enumerate(box["opts"]) if o["sel"]), None)
        if i is None or j is None or not ps.keys(pid, "down" if i > j else "up"):
            return False
        time.sleep(0.2)
    return False


def _back_out(pid):
    ps.leave(pid)


def cancel(pane):
    """只在面板/确认框还开着时退；认不出就什么都不发。"""
    pid = pane["id"]
    with mirror_draft.pane_lock(pid):
        why = ps.leave(pid)
    if why:
        return 502, why
    return 200, json.dumps({"ok": True})
