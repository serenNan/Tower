"""最终 pane 图：SID 显式 > pane 显式 > 已有严格证明；无 SID 仍有稳定 pane 身份。"""
from tower_plugins.messages import pane_parent as mirror_pane_parent

MAX_DEPTH = 64


def _add(edges, child, parent):
    node, seen = parent, {child}
    while node in edges and node not in seen and len(seen) <= MAX_DEPTH:
        seen.add(node); node = edges[node]
    if node in seen or len(seen) > MAX_DEPTH:
        return False
    edges[child] = parent
    return True


def _detected(rows):
    out = {pid: p['owner'] for pid, p in rows.items() if p.get('owner') in rows}
    for parent in rows.values():
        for c in parent.get('codex') or []:
            if c.get('id') in rows:
                out.setdefault(c['id'], parent['id'])
    return out


def _sid_rows(rows):
    present, dup_sids = {}, set()
    for p in rows.values():
        sid = p.get('sid')
        if not sid:
            continue
        if sid in present and present[sid]['id'] != p['id']:
            dup_sids.add(sid)
        present.setdefault(sid, p)
    for sid in dup_sids:
        present.pop(sid, None)
    return present, dup_sids


def _graph(rows, explicit, records, detected, path):
    present, dup_sids = _sid_rows(rows)
    dup_panes = {p['id'] for p in rows.values() if p.get('sid') in dup_sids}
    active, blocked = mirror_pane_parent.evaluate(records, rows, path)
    final, sources = {}, {}
    sid_children = ({present[c]['id'] for c in explicit if c in present}
                    | {p['id'] for p in rows.values() if p.get('sid') in explicit and p.get('sid') in dup_sids})
    for child, parent in sorted(explicit.items()):
        if child in dup_sids:
            for p in rows.values():
                if p.get('sid') == child:
                    blocked[p['id']] = '登记的父会话离线或身份歧义'
            continue
        if child not in present:
            continue
        pid = present[child]['id']
        if parent not in present:
            blocked[pid] = '登记的父会话离线或身份歧义'
            continue
        blocked.pop(pid, None)
        if _add(final, pid, present[parent]['id']):
            sources[pid] = 'sid'
    for child, parent in sorted(active.items()):
        if child in sid_children or child not in rows or parent not in rows:
            continue
        if _add(final, child, parent):
            sources[child] = 'pane'
        else:
            blocked[child] = '登记的父子图成环'
    reserved = sid_children | set(records or {}) | set(blocked)
    for child, owner in sorted(detected.items()):
        if (child not in reserved and child in rows and owner in rows
                and child not in dup_panes and owner not in dup_panes):
            if _add(final, child, owner):
                sources[child] = 'proof'
    return final, sources, blocked, present, dup_sids


def _cards(rows, final, sources, blocked, explicit, present, dup_sids):
    by_sid = {sid: p['id'] for sid, p in present.items()}
    for p in rows.values():
        cards = p.get('codex') or []
        kept = []
        for c in cards:
            if c.get('sid') in dup_sids:
                continue
            child = c.get('id') or by_sid.get(c.get('sid'))
            if child in rows or c.get('sid') in explicit:
                if final.get(child) != p['id']:
                    continue
            kept.append(c)
        if cards:
            p['codex'] = kept
    for child, owner in final.items():
        p = rows[child]; p['owner'] = owner; p['parent_source'] = sources[child]
        if sources[child] != 'proof':
            p['parent'] = owner
        rows[owner].setdefault('subs', []).append({k: p.get(k) for k in
            ('id', 'sid', 'agent', 'name', 'status', 'identity_pending')})
    for child, reason in blocked.items():
        if child in rows and child not in final:
            rows[child]['parent_invalid'] = reason
    for sid, parent in explicit.items():
        if sid in present and parent not in present and parent not in dup_sids:
            present[sid]['parent_offline'] = parent


def apply(groups, explicit, records, path, detected=None):
    rows = {p['id']: p for _, ps in groups for p in ps if p.get('id')}
    present, _ = _sid_rows(rows)
    if detected is None:
        detected = _detected(rows)
    else:
        detected = {present.get(c, {}).get('id', c): present.get(p, {}).get('id', p)
                    for c, p in detected.items()}
    for p in rows.values():
        for key in ('owner', 'subs', 'parent', 'parent_offline', 'parent_invalid', 'parent_source'):
            p.pop(key, None)
    final, sources, blocked, present, dup_sids = _graph(rows, explicit, records, detected, path)
    _cards(rows, final, sources, blocked, explicit, present, dup_sids)
    return groups


def apply_from_store(groups, explicit, path, detected=None):
    return apply(groups, explicit, mirror_pane_parent.load(path), path, detected)


def inherit_hubs(groups):
    rows = {p['id']: p for _, ps in groups for p in ps if p.get('id')}
    memo = {}

    def resolve(pid, seen):
        if pid in memo:
            return memo[pid]
        p = rows[pid]; owner = p.get('owner')
        value = p.get('hub') if owner not in rows or pid in seen or len(seen) > MAX_DEPTH else resolve(owner, seen | {pid})
        memo[pid] = value
        return value

    for pid, p in rows.items():
        value = resolve(pid, set())
        if value and value != 'aside':
            p['hub'] = value
    for p in rows.values():
        for c in (p.get('subs') or []) + (p.get('codex') or []):
            if c.get('id') in rows:
                c['hub'] = rows[c['id']].get('hub')
