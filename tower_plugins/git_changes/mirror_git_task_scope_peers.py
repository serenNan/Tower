"""可信记录：哪些会话的转录可以证明这棵树属于本任务，以及它们给的事件。

可信记录 = 真实父子登记 + 成功创建记录，两条都不猜：
- 本会话：直接读自己的转录；
- 已核直接执行者：登记表里 parent_anchor 指向本 pane 的子会话。执行者干完就被关掉
  是常规收尾（树还要等合），所以只要历史锚点/SID 可核、tree 仍在，就不因 child
  不在 live 名单而丢；显式撤销、pane 号被别的 SID 占用、缺锚点仍一律拒。

只用调用方已经取到的 pane 快照核身份，不为核父子再列一次 pane、不扫别人的日志。
"""
import json
from tower_app.features.web.core import fail_log

_DB_DEFAULT = []


def peers(pane, panes=None):
    """-> [(pane, sid, transcript)]；父登记不可信就只留自己。"""
    import tower_app.features.web.core.mirror_transcript as mirror_transcript
    rows = []
    sid = _sid(pane)
    if sid:
        rows.append((pane.get("id") or "", sid,
                     mirror_transcript.transcript_path({"sid": sid, "agent": pane.get("agent")})))
    rows.extend(_children(pane, sid, panes))
    return rows


def _sid(pane):
    if not isinstance(pane, dict):
        return ""
    return pane.get("sid") or (pane.get("agent_session") or {}).get("value") or ""


def _children(pane, sid, panes=None):
    """已核直接执行者（子 pane 已关也认）；撤销/复用/缺锚点仍拒。"""
    if not sid or not isinstance(pane, dict):
        return []
    try:
        from tower_app.features.web.core import mirror_plugins
        import tower_app.features.web.core.mirror_transcript as mirror_transcript
        records = mirror_plugins.ask("sessions.pane_parents", _db_path(), default={}, safe=True)
        if not records:
            return []
        known = panes if panes is not None else _panes()
        live = {p.get("id"): _ident(p) for p in known or []}
    except Exception:
        fail_log.note()
        return []
    me = pane.get("id") or ""
    mine = _ident(pane)
    out = []
    for child_pane, record in records.items():
        row = _child(child_pane, record, me, mine, live)
        if not row:
            continue
        sid, runtime = row
        path = mirror_transcript.transcript_path({"sid": sid, "agent": runtime})
        if path:
            out.append((child_pane, sid, path))
    return out


def _child(child_pane, record, me, mine, live):
    """单条登记 -> (child_sid, runtime) 或 None。"""
    if not isinstance(record, dict) or record.get("invalid_reason"):
        return None                                    # 已撤销/已写失效原因
    child, parent = _anchor(record, "child_anchor"), _anchor(record, "parent_anchor")
    if not child or not parent or not me:
        return None                                    # 缺锚点：核不了身份
    if parent.get("pane") != me or child.get("pane") != child_pane:
        return None                                    # 不是我的直接执行者
    online = live.get(child_pane) or {}
    stated, seen = child.get("session_id"), online.get("session_id")
    if not (stated or seen):
        return None                                    # 两边都没 SID
    if stated and seen and stated != seen:
        return None                                    # pane 号被复用：身份矛盾
    if _conflict(child, online) or _conflict(parent, live.get(me)):
        return None
    if mine and live.get(me) is not None and _conflict(parent, mine):
        return None
    return stated or seen, child.get("runtime")


def _ident(row):
    """pane 行 -> 核锚点用的身份字段（缺就当没有，绝不补默认值）。

    会话快照里 pane 号在 `id`、SID 在 `sid`、运行时在 `agent`；登记表用另一套键名。"""
    if not isinstance(row, dict):
        return {}
    return {"pane": row.get("pane") or row.get("id"),
            "terminal_id": row.get("terminal_id"),
            "workspace_id": row.get("workspace_id"),
            "tab_id": row.get("tab_id"),
            "session_id": row.get("session_id") or row.get("sid"),
            "runtime": row.get("runtime") or row.get("agent")}


def _anchor(record, key):
    try:
        value = json.loads(record.get(key) or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    out = {k: value.get(k) for k in ("pane", "terminal_id", "workspace_id", "tab_id", "session_id", "runtime")}
    out["pane"] = out["pane"] or value.get("id")
    return out if out["pane"] else {}


def _conflict(anchor, ident):
    """同一 pane 号下两边都有的身份字段必须一致；对端不在 live 时不算冲突。"""
    if not ident:
        return False
    for key, value in anchor.items():
        if key == "pane" or value in (None, ""):
            continue
        other = ident.get(key)
        if other not in (None, "") and other != value:
            return True
    return False


def _panes():
    """兜底：调用方没给 pane 快照时才向会话列表要（共享快照，不每次重新发现）。"""
    try:
        import tower_app.features.web.chat.mirror_sessions as sess
        return [p for _, ps in sess.sessions() or [] for p in ps]
    except Exception:
        fail_log.note()
        return []


def _db_path():
    """与 tower_app.agent_message_store.database_path() 同口径的只读库路径。

    环境变量每次调用都读（override 可随时变，绝不缓存）；只有回落到源码位置的默认
    路径才按进程缓存一次——它是纯路径定位，重算只会让每次解析多一轮 realpath。
    登记表内容仍照旧走 mirror_pane_parent 的 TTL，不在这里加任何失效逻辑。"""
    import os
    import tower_app.features.web.chat.mirror_parent as mirror_parent
    if os.environ.get("TOWER_AGENT_MESSAGES_DB"):
        return str(mirror_parent.database_path())
    if not _DB_DEFAULT:
        _DB_DEFAULT.append(str(mirror_parent.database_path()))
    return _DB_DEFAULT[0]
