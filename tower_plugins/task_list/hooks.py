"""任务列表插件给核心与其他插件提供的口子（对应 plugin.json 的 provides）。按需导入以保持 MCP 轻量。"""


def chat_css():
    from tower_plugins.task_list import mirror_goal_card as card, mirror_goal_sheet as sheet
    return card.CSS + sheet.CSS


def chat_js():
    from tower_plugins.task_list import mirror_goal_card as card, mirror_goal_sheet as sheet, mirror_recap as recap
    return recap.JS + card.JS + sheet.JS


def chat_buttons(pane, tok, guest):
    from tower_plugins.task_list import mirror_goal_sheet as sheet
    return sheet.button()


def chat_tail(pane, data, tok, guest):
    from tower_plugins.task_list import mirror_goal_card as card, mirror_goal_sheet as sheet
    return card.box(data.get("goals")) + sheet.sheet()


def render(pane, line, plan=None):
    from tower_plugins.task_list import mirror_goal_card as card
    return card.render(pane, line, plan)


def read(pane, line=None):
    from tower_plugins.task_list import mirror_goal_card as card
    return card._read(pane, line)


def waits_on_user(goal):
    from tower_plugins.task_list import goal_store
    return goal_store.waits_on_user(goal)


def goals_dir():
    from tower_plugins.task_list import goal_store
    return goal_store.goals_dir()


def mcp_instructions():
    from tower_plugins.task_list import goal_mcp
    return goal_mcp.INSTRUCTIONS


def mcp_register(server, resolve, service=None):
    from tower_plugins.task_list import goal_mcp
    assignee_resolve = goal_mcp.service_assignee_resolver(service) if service is not None else None
    return goal_mcp.add_tools(server, resolve, assignee_resolve)


def mcp_key(pane_id=None, session_id=None):
    from tower_plugins.task_list import goal_store
    return goal_store.key_for(pane_id, session_id)[0]
