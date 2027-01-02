"""机器人的接口：列表顶上的机器人区、菜单和弹窗都走这里；没有独立页面，旧地址转到会话页。"""
import json
import uuid

from tower_app.plugin_api import JSON, Reply
from tower_app.features.web.core import mirror_icons as icons, mirror_plugins as plugins, session_meta
from . import avatar_art, avatars, launch, memo, mention, peers, snapshot as bots_snapshot, store


def _json_reply(data, status=200):
    return Reply(json.dumps(data, ensure_ascii=False), status, JSON)


def page(ask):
    return Reply("", 302, "text/html; charset=utf-8", (("Location", "/s"),))


def feed(ask):
    data = bots_snapshot.snapshot()
    if data is None:
        return _json_reply({"error": "会话服务暂不可用"}, 503)
    kept = store.load()
    return _json_reply({**data, "style": kept["style"], "motion": kept["motion"], "templates": store.templates(), "icons": [{"key": k, "name": n, "path": icons.path(k)} for k, n in store.ICON_CHOICES]})


def gallery(ask):
    return _json_reply(avatars.gallery())


_KEEP = (("Cache-Control", "private, max-age=31536000, immutable"), ("X-Content-Type-Options", "nosniff"))


def planet(ask):
    """自带的星球图。"""
    path = avatar_art.planet_path((ask.query.get("f") or [""])[0])
    return Reply(path.read_bytes(), 200, avatars.MIMES["webp"], _KEEP) if path else _json_reply({"error": "没有这张图"}, 404)


def avatar(ask):
    """上传的头像；文件名跟着内容走，内容不会变，浏览器可以一直存着。"""
    path = avatars.image_path((ask.query.get("f") or [""])[0])
    if not path:
        return _json_reply({"error": "没有这张图"}, 404)
    return Reply(path.read_bytes(), 200, avatars.MIMES[path.suffix[1:]], _KEEP)


def mentions(ask):
    pane = (ask.query.get("pane") or [""])[0]
    return _json_reply(mention.mentions_for(pane))


def call(ask):
    """从任意会话 @ 机器人直达投递（休眠自动唤醒），不打扰当前会话。"""
    body = ask.data
    if not isinstance(body, dict):
        return _json_reply({"error": "请求体必须是 JSON 对象"}, 400)
    try:
        res = mention.call_bot(body.get("pane"), body.get("bot_id"), body.get("text"))
    except launch.Refused as exc:
        return _json_reply({"error": str(exc)}, exc.status)
    except ValueError as exc:
        return _json_reply({"error": str(exc)}, 400)
    return _json_reply(res)


def origin(ask):
    """来信在发信那边对应哪一条：右侧展开时停过去。"""
    got = {k: (ask.query.get(k) or [""])[0] for k in ("pane", "id", "from")}
    return _json_reply({"id": peers.origin(got["pane"], got["id"], got["from"])})


def _pane(bot):
    """这个机器人现在的窗口；读不到会话列表抛 Refused，不当成没启动。"""
    groups = bots_snapshot.sessions.sessions()
    if groups is None:
        raise launch.Refused("会话服务暂不可用，请稍后再试", 503)
    bots_snapshot.sessions._enrich(groups)
    return bots_snapshot.find_panes(groups).get(bot["name"]) if bot else None


def _sync_hub(pane, hub, force=False):
    if pane and (force or pane.get("hub") != hub):
        session_meta.update(pane["id"], group=hub)  # 会话自己记过归属的，跟着机器人的分组走


def save(ask):
    body = ask.data
    if not isinstance(body, dict):
        return _json_reply({"error": "请求体必须是 JSON 对象"}, 400)
    try:
        if body.get("avatar_image"):
            body = {**body, "avatar": avatars.keep_image(body["avatar_image"])}
        kept = store.load()["bots"].get(body.get("id"))
        old = store.find(body.get("id"), body.get("was"))
        pane = _pane(old)
        if old and str(body.get("name") or "").strip() != old["name"]:
            why = bots_snapshot.fixed_name(old["name"], plugins.ask("resident.daily_names", default=(), safe=True) or ())
            if why:
                return _json_reply({"error": why}, 409)
        saved = store.save_profile(body)
        renamed = bool(pane) and saved["name"] != old["name"]
        if renamed:
            try:
                launch.rename(pane["id"], old["name"], saved["name"], old["hub"])  # 归属下面再换：没改成时退回的才是原来那边
            except launch.Refused:
                store.restore_profile(saved["id"], kept)
                raise
        _sync_hub(pane, saved["hub"], renamed and saved["hub"] != old["hub"])  # 改名时先写回了原归属，pane 里那份已经不准
    except launch.Refused as exc:
        return _json_reply({"error": str(exc)}, exc.status)
    except ValueError as exc:
        return _json_reply({"error": str(exc)}, 400)
    if old and old["name"] != saved["name"]:
        if saved["name"] and old["name"] in (plugins.ask("session.sleep_exempt_names", safe=True) or ()):
            plugins.ask("session.set_sleep_exempt", old["name"], False, safe=True)
            plugins.ask("session.set_sleep_exempt", saved["name"], True, safe=True)
    if isinstance(body.get("no_sleep_tip"), bool):
        plugins.ask("session.set_sleep_exempt", saved["name"], body["no_sleep_tip"], safe=True)
    bots_snapshot.invalidate_cache()
    return _json_reply({"ok": True, "bot": saved})


def arrange(ask):
    if not isinstance(ask.data, dict):
        return _json_reply({"error": "请求体必须是 JSON 对象"}, 400)
    try:
        bot = store.find(ask.data.get("id"), ask.data.get("name")) if ask.data.get("op") == "move" else None
        pane = _pane(bot) if bot else None
        store.arrange(ask.data)
        if bot:
            _sync_hub(pane, store.find(bot["id"])["hub"])
    except launch.Refused as exc:
        return _json_reply({"error": str(exc)}, exc.status)
    except ValueError as exc:
        return _json_reply({"error": str(exc)}, 400)
    bots_snapshot.invalidate_cache()
    return _json_reply({"ok": True})


def memo_list(ask):
    try:
        data = memo.read((ask.query.get("id") or [""])[0])
    except ValueError as exc:
        return _json_reply({"error": str(exc)}, 400)
    return _json_reply({**{k: data[k] for k in memo.KINDS}, "max": memo.NOTES, "why": memo.WHY})


def memo_change(ask):
    """用户动规矩和笔记；日志只记做了什么，不记内容。"""
    body, run_id = ask.data, uuid.uuid4().hex[:8]
    if not isinstance(body, dict):
        return _json_reply({"error": "请求体必须是 JSON 对象"}, 400)
    op, n = str(body.get("op") or "")[:16], body.get("n")
    try:
        bot = store.keep(body.get("id"), body.get("name"))
        if not bot:
            return _json_reply({"error": "没有这个机器人，刷新一下再试"}, 404)
        memo.change(bot["id"], op, n if isinstance(n, int) else 0, str(body.get("text") or ""))
    except ValueError as exc:
        store.log_event(run_id, "memo", f"op={op} {type(exc).__name__}:{str(exc)[:80]}", ok=False)
        return _json_reply({"error": str(exc)}, 400)
    store.log_event(run_id, "memo", f"id={bot['id']} op={op}")
    return _json_reply({"ok": True})


def launch_options(ask):
    try:
        return _json_reply(launch.options())
    except launch.Refused as exc:
        return _json_reply({"error": str(exc)}, exc.status)


def start(ask):
    if not isinstance(ask.data, dict):
        return _json_reply({"error": "请求体必须是 JSON 对象"}, 400)
    try:
        return _json_reply(launch.start(ask.data))
    except launch.Refused as exc:
        return _json_reply({"error": str(exc)}, exc.status)


def delete(ask):
    body = ask.data
    if not isinstance(body, dict):
        return _json_reply({"error": "请求体必须是 JSON 对象"}, 400)
    try:
        result = store.delete_profile(body.get("id"), body.get("name"))
    except ValueError as exc:
        return _json_reply({"error": str(exc)}, 400)
    try:
        memo.retire(result["id"])
    except (ValueError, OSError) as exc:  # 机器人已经删了，别因为留底没成就说没删
        store.log_event(uuid.uuid4().hex[:8], "memo-retire", f"id={result['id']} {type(exc).__name__}", ok=False)
    bots_snapshot.invalidate_cache()
    return _json_reply({"ok": True, **result})
