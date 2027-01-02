"""会话工作/个人归属：台账 > 常驻名字 > 个人管家后台 > 同 tab 的已知会话 > 个人 workspace > 工作。"""

import tower_app.features.web.home.mirror_docs_index as dix
import tower_app.features.web.home.mirror_workgroup as wg
from tower_app.features.web.core import mirror_plugins as plugins, session_meta

PERSONAL_SPACES = frozenset(("w3J", "w3R", "w3N"))
PERSONAL_WORKSPACES = frozenset(("w3R", "w3N"))
RESIDENT_HUBS = {
    "工作总管": "work", "部署台": "work", "飞书台账": "work",
    "单部署多用户": "work", "日报审核台": "work",
    "个人总管": "personal", "电脑体检台": "personal",
    "语音前台": "personal", "小红书写稿": "personal",
}
ASIDE = "aside"  # 收在某个插件页面里的后台会话：不进 /s 侧栏与「待你指示」


def is_aside(pane, sids, pane_hint):
    """这个 herdr pane 是不是收起来的后台会话：sid 跟会话发现同口径，没 sid 才退回 pane 提示。"""
    from tower_app.features.web.home import mirror_session_discovery as disc
    sid = disc.session_id(pane) or ""
    return sid in sids if sid else bool(pane_hint) and pane.get("pane_id") == pane_hint


def _known(pane, tasks, overrides=None):
    task = tasks.get(pane["pane_id"])
    if task is not None:
        hub = task.get("hub")
        return hub if hub in ("work", "personal") else "personal" if task.get("space") in PERSONAL_SPACES else "work"
    saved = session_meta.group_of(pane["pane_id"], pane.get("sid") or "")
    if saved:
        return saved
    name = (pane.get("label") or pane.get("terminal_title_stripped") or "").strip()
    if overrides is None:
        overrides = plugins.ask("bots.hub_overrides", default=None, safe=True)
    if isinstance(overrides, dict) and name in overrides and overrides[name] in ("work", "personal"):
        return overrides[name]
    return RESIDENT_HUBS.get(name)


def annotate(panes, groups):
    """两阶段判定，未知会话即使在已知会话之前也能继承；不跨 workspace/tab。"""
    tasks = dix.by_pane()
    overrides = plugins.ask("bots.hub_overrides", default={}, safe=True) or {}
    known = {p["pane_id"]: _known(p, tasks, overrides=overrides) for p in panes}
    sids, pane_hint = plugins.ask("session.aside", default=(set(), ""), off=True)  # 台账/常驻优先：挂了台账或叫常驻名字的保持原归属
    hidden = {p["pane_id"] for p in panes if not known[p["pane_id"]] and is_aside(p, sids, pane_hint)}
    tabs = {}
    for p in panes:
        if p.get("tab_id") and known[p["pane_id"]]:
            tabs.setdefault((p.get("workspace_id"), p["tab_id"]), known[p["pane_id"]])
    hubs = {p["pane_id"]: known[p["pane_id"]] or (ASIDE if p["pane_id"] in hidden else
            (tabs.get((p.get("workspace_id"), p["tab_id"])) if p.get("tab_id") else None) or
            ("personal" if p.get("workspace_id") in PERSONAL_WORKSPACES else "work"))
            for p in panes}
    for _, ps in groups:
        for p in ps:
            p["hub"] = hubs[p["id"]]
            p["company"], p["cat"] = wg.task_info(tasks.get(p["id"]) or {})
            for child in p.get("codex", []):
                child["hub"] = hubs[child["id"]]
    for _, ps in groups:
        for p in ps:
            if p.get("owner") in hubs and hubs[p["owner"]] != ASIDE:
                p["hub"] = hubs[p["owner"]]  # 缩进的独立 Codex 跟着开它的会话进同一个页签（管家后台不向子会话传播）
