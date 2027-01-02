"""停放时顺带收执行者窗口：只认登记在源 pane 下的子 pane，按 herdr 只读状态判能不能收。

为什么单开一份：同一套判据要给两处用——/parking 页的按钮资格（热路径，必须限时 + 短缓存）
和 park_chain 关主窗口前（不可逆动作，必须现读一次）。判据只有一处，「按钮说不能停」和
「关窗时真拒绝」才不会是两套说法。

只认显式登记关系（`agent_pane_parents`，由 `msg.py set-pane-parent` 写），不按 tab/名字猜。
"""
import json
import threading
import time

from tower_app.features.web.core import fail_log
import tower_app.features.sessions.session_live as session_live

IDLE = ('idle', 'done')
UNKNOWN = '读不到执行者窗口状态（herdr 无回应），先不能收'
TTL, READ_TIMEOUT, MAX_KEYS = 2.0, 2.0, 32
_CACHE, _LOCK = {}, threading.Lock()


def children(park_pane):
    """登记在 park_pane 下的子 pane（升序）；登记表读不到抛 LookupError，绝不当「没有」。"""
    if not park_pane:
        return []
    rows = session_live.msg_db_rows('SELECT child_pane,parent_anchor,invalid_reason FROM agent_pane_parents')
    if rows is None:  # 库还没建也算读不到：跟 park_route 一个口径，不把「查不了」当「没有执行者」
        raise LookupError('执行者登记表读不到，判不了有没有在跑的执行者')
    out = set()
    for row in rows:
        if str(row.get('invalid_reason') or '').strip():
            continue  # 已失效的登记不算（那一端已经退出或换了锚点）
        try:
            parent = json.loads(row.get('parent_anchor') or '{}')
        except ValueError:
            raise LookupError('执行者登记的父锚点坏了，判不了有没有在跑的执行者') from None
        if isinstance(parent, dict) and parent.get('pane') == park_pane:
            out.add(str(row.get('child_pane') or ''))
    return sorted(p for p in out if p)


def busy_reason(panes, timeout=READ_TIMEOUT):
    """有任何一个子 pane 不是 idle/done（含状态不明）就返回原因；空串=全都收得动。"""
    panes = [p for p in panes or [] if p]
    if not panes:
        return ''
    status = _status(panes, timeout)
    if status is None:
        return UNKNOWN
    busy = [(p, status[p] or '状态不明') for p in panes if p in status and status[p] not in IDLE]
    if not busy:
        return ''
    return '执行者还在干活：' + '、'.join(f'{p}（{s}）' for p, s in busy)


def blocking(park_pane, fresh=False):
    """按钮资格用的阻断原因：2 秒内复用同一次读取（会话页每轮增量刷新都会问一遍）。"""
    if not park_pane:
        return ''
    now = time.monotonic()
    if not fresh:
        hit = _CACHE.get(park_pane)
        if hit and now - hit[0] < TTL:
            return hit[1]
    try:
        reason = busy_reason(children(park_pane))
    except LookupError as exc:
        reason = str(exc)
    with _LOCK:
        _CACHE[park_pane] = (time.monotonic(), reason)
        while len(_CACHE) > MAX_KEYS:
            _CACHE.pop(next(iter(_CACHE)))
    return reason


def _status(panes, timeout):
    """pane -> herdr 的 agent_status；返回里没有就代表那个 pane 已经不存在了。读不到 -> None。"""
    want, got = set(panes), {}
    for ws in sorted({p.split(':', 1)[0] for p in want}):
        try:
            rows = session_live.panes(ws, timeout=timeout)
        except Exception:  # herdr 不在、超时、返回格式不明：都当读不到，不猜成空闲
            fail_log.note()
            return None
        for row in rows:
            if row.get('pane_id') in want:
                got[row['pane_id']] = str(row.get('agent_status') or '')
    return got
