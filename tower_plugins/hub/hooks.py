"""总管派活插件提供给核心的口子实现（全部按需延迟导入，避免 CLI/轻量入口拉起网页依赖）。"""
import json


def title_map():
    from tower_plugins.hub.web_ledger import mirror_ledger_data as ledger_data
    return ledger_data.title_map()


def sync_tag(body):
    from tower_plugins.hub.web_ledger import mirror_ledger_tag_api as ledger_tag
    return ledger_tag.post(body)


def sync_title(body):
    from tower_plugins.hub.web_ledger import mirror_ledger_title_api as ledger_title
    return ledger_title.post(body)


def by_pane(path=None):
    from tower_plugins.hub.web_ledger import mirror_ledger_data as ledger_data
    target = path if path is not None else ledger_data.tasks_path()
    try:
        ts = json.loads(target.read_text(encoding="utf-8")).get("tasks", [])
    except (OSError, ValueError, AttributeError):
        return {}
    return {t["pane"]: t for t in ts if t.get("pane") and t.get("state") != "closed"}


def quota_roles_panel(summary):
    from tower_plugins.hub.dispatch import mirror_quota_roles as quota_roles
    return {
        "css": quota_roles.CSS,
        "card": quota_roles.card(summary),
        "js": quota_roles.JS,
    }


def quota_roles_post(body):
    from tower_plugins.hub.dispatch import mirror_quota_roles as quota_roles
    return quota_roles.post(body)



def ledger():
    from tower_plugins.hub.web_ledger import mirror_ledger_data as ledger_data
    return ledger_data.load()


def daily_names():
    """每天早上自动交接重启的常驻台 {名字: 重启时认的 agent 标识}。"""
    from tower_plugins.hub.board import resident_restart
    return {row[0]: row[1] for row in resident_restart.residents()}
