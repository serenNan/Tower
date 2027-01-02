"""实时进度插件给核心与其他插件提供的口子（对应 plugin.json 的 provides）。按需导入以保持 MCP/钩子轻量。"""


def card(sid, replayed, act=None, turn=None):
    from tower_plugins.live_progress import mirror_todo_tail
    return mirror_todo_tail.card(sid, replayed, act=act, turn=turn)


def load(sid):
    from tower_plugins.live_progress import mirror_todo_tail
    return mirror_todo_tail.load(sid)


def stamp(sid):
    from tower_plugins.live_progress import mirror_todo_tail
    return mirror_todo_tail.stamp(sid)


def turn(path):
    from tower_plugins.live_progress import mirror_todo_tail
    return mirror_todo_tail.turn(path)


def replay(events, whole):
    from tower_app.features.web.chat import mirror_todo
    return mirror_todo.replay(events, whole)


def item(content, status, active_form="", owner=None):
    from tower_app.features.web.chat import mirror_todo
    return mirror_todo._item(content, status, active_form, owner)


def owner_panes():
    from tower_plugins.live_progress import mirror_todo_owner
    return mirror_todo_owner.panes()


def kick(sid, transcript, agent=None):
    from tower_plugins.live_progress import draft_kick
    return draft_kick.kick(sid, transcript, agent=agent)


def writer_mode(sid=None):
    from tower_plugins.live_progress import todo_writer_mode
    return todo_writer_mode.writer_of(sid)


def mcp_instructions(session_id=None):
    from tower_plugins.live_progress import todo_mcp
    return todo_mcp.instructions_for(session_id)


def mcp_register(server, resolve):
    from tower_plugins.live_progress import todo_mcp
    return todo_mcp.add_tools(server, resolve)
