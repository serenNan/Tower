"""待办插件给核心与提醒插件提供的口子（对应 plugin.json 的 provides）。"""


def head():
    from tower_plugins.todo import mirror_backlog
    return mirror_backlog.HEAD


def items():
    from tower_plugins.todo import mirror_backlog
    return mirror_backlog.items()


def change(op, idx=None, text="", today=None):
    from tower_plugins.todo import mirror_backlog
    return mirror_backlog.change(op, idx, text, today)


def post(data):
    from tower_plugins.todo import mirror_backlog_ui
    return mirror_backlog_ui.post(data)
