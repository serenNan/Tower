"""休眠 HTTP API：配置读写（总开关/闲置分钟/免休眠黑名单）、单会话手动休眠/唤醒/免休眠切换。"""
import json

from tower_plugins.sleep import sleep_guard as guard
from tower_plugins.sleep import sleep_ops as ops
from tower_plugins.sleep import sleep_store as store

JSON = "application/json"
BODY_MAX = 4096


def _json(data):
    return json.dumps(data, ensure_ascii=False)


def _find_pane(sessions_fn, pane_id):
    groups = sessions_fn() or []
    all_panes = [p for _, ps in groups for p in ps]
    pane = next((p for p in all_panes if p.get("id") == pane_id), None)
    return pane, all_panes


def info_for_pane(pane):
    """给会话页渲染按钮与建议条状态：是否休眠、是否在黑名单、是否建议休眠、是否允许休眠。"""
    if not isinstance(pane, dict) or not pane.get("id"):
        return None
    pid = pane["id"]
    cfg = store.get_config()
    sleeping = bool(store.load_snapshot(pid)) or pane.get("status") == store.SLEEP_STATUS
    exempt = store.is_blacklisted(pane, cfg)
    if pane.get("status") == "在跑" and store.get_suggestion(pid):
        store.clear_suggestion(pid)
    ok, reason = (True, "") if sleeping else guard.can_sleep(pane, cfg=cfg, manual=True)
    sug = None if (sleeping or exempt or not cfg["enabled"]) else store.get_suggestion(pid)
    return {
        "pane": pid,
        "name": pane.get("name") or pid,
        "sleeping": sleeping,
        "exempt": exempt,
        "eligible": ok,
        "reason": reason,
        "enabled": cfg["enabled"],
        "idle_minutes": cfg["idle_minutes"],
        "suggested": bool(sug and ok),
        "idle_minutes_actual": int(sug.get("idle_minutes") or cfg["idle_minutes"]) if sug else 0,
    }


def get_config():
    return 200, _json(store.get_config())


def post_config(body):
    if not isinstance(body, dict):
        return 400, _json({"ok": False, "error": "请求体必须是 JSON 对象"})
    allowed = {"enabled", "idle_minutes", "blacklist", "auto_enabled", "auto_hours"}
    patch = {k: v for k, v in body.items() if k in allowed}
    if "idle_minutes" in patch:
        try:
            mins = int(patch["idle_minutes"])
        except (TypeError, ValueError):
            return 400, _json({"ok": False, "error": "闲置时长必须是整数分钟"})
        if not store.MIN_IDLE_MINUTES <= mins <= store.MAX_IDLE_MINUTES:
            return 400, _json({"ok": False, "error": f"闲置时长需在 {store.MIN_IDLE_MINUTES}–{store.MAX_IDLE_MINUTES} 分钟之间"})
        patch["idle_minutes"] = mins
    if not isinstance(patch.get("auto_enabled", False), bool):
        return 400, _json({"ok": False, "error": "自动休眠只能是开或关"})
    if patch.get("auto_hours", store.AUTO_HOURS[0]) not in store.AUTO_HOURS:
        return 400, _json({"ok": False, "error": "自动休眠时长只能选 " + "、".join(map(str, store.AUTO_HOURS)) + " 小时"})
    if "blacklist" in patch and not isinstance(patch["blacklist"], list):
        return 400, _json({"ok": False, "error": "黑名单必须是列表"})
    cfg = store.save_config(patch)
    return 200, _json({"ok": True, "config": cfg})


def post_sleep(pane_id, sessions_fn):
    pane, all_panes = _find_pane(sessions_fn, pane_id)
    if not pane:
        return 404, _json({"ok": False, "error": "找不到该会话"})
    ok, msg = ops.sleep_pane(pane, manual=True, reason="manual", all_panes=all_panes)
    return (200 if ok else 409), _json({"ok": ok, "message": msg, "sleeping": ok})


def post_wake(pane_id):
    ok, msg, pid = ops.wake_pane(pane_id)
    return (200 if ok else 502), _json({"ok": ok, "message": msg, "pane": pid, "sleeping": not ok})


def post_exempt(pane_id, body, sessions_fn):
    pane, _ = _find_pane(sessions_fn, pane_id)
    target = (body or {}).get("target") if isinstance(body, dict) else None
    key = str(target or (pane.get("name") if pane else "") or pane_id).strip()
    exempt = body.get("exempt") if isinstance(body, dict) and "exempt" in body else None
    try:
        cfg, now_exempt = store.toggle_blacklist(key, exempt=exempt)
    except ValueError as exc:
        return 400, _json({"ok": False, "error": str(exc)})
    if now_exempt:
        store.clear_suggestion(pane_id)
    return 200, _json({"ok": True, "target": key, "exempt": now_exempt, "config": cfg})


def post_dismiss(pane_id):
    pid = str(pane_id or "").strip()
    if not pid:
        return 400, _json({"ok": False, "error": "缺少窗格编号"})
    store.touch_activity(pid)
    return 200, _json({"ok": True, "pane": pid, "dismissed": True})
