"""额度插件的网页路由入口：/quota、/quota/m、POST /quota/roles、POST /quota/refresh、POST /quota/tip。"""
import json

from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.plugin_api import JSON, Reply
from tower_plugins.quota import mirror_quota_page, mirror_quota_refresh, tip


def page(ask):
    return Reply(mirror_quota_page.page(ask.csrf))


def feed(ask):
    q = ask.query
    data = mirror_quota_page.feed(
        q.get("t", ["left"])[0],
        q.get("r", [None])[0],
        q.get("g", ["session"])[0],
        q.get("agent", [""])[0],
        q.get("order", ["cost"])[0],
        q.get("hub", ["all"])[0],
    )
    return Reply(json.dumps(data), type=JSON)


def roles(ask):
    got = plugins.ask("quota.roles_post", ask.data, default=None)
    if got is None:  # 派活分工归总管派活插件，它没开就没有这张卡
        return Reply("not found", status=404, type="text/plain; charset=utf-8")
    status, body = got
    return Reply(body, status=status, type=JSON)


def refresh(ask):
    status, body = mirror_quota_refresh.post(ask.data)
    return Reply(body, status=status, type=JSON)


def tip_post(handler, _path, _data):
    """POST /quota/tip：{pane, action: hide|switch} 或 {id, action: status|retry|cancel|drop}。"""
    from tower_plugins.quota import hooks
    body = handler._json(512)
    body = body if isinstance(body, dict) else {}
    action, pane_id, job = (body.get(k) if isinstance(body.get(k), str) else "" for k in ("action", "pane", "id"))
    if action in ("status", "retry", "cancel", "drop") and job:
        code, got = tip.follow(job, action)
    elif action in ("hide", "switch") and pane_id:
        pane = handler._pane(pane_id, force=True)
        if not pane or not pane.get("sid"):
            code, got = 404, {"error": "找不到这个会话"}
        else:
            code, got = (tip.hide if action == "hide" else tip.switch)(pane, hooks.model_of)
    else:
        code, got = 400, {"error": "请求字段无效"}
    return handler.reply(code, json.dumps(got, ensure_ascii=False), JSON)
