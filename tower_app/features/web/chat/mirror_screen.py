"""补充CLI当前公开屏幕，复用现有读屏锁/TTL，不保存、不发送按键。"""
from datetime import datetime, timezone
from tower_app.features.web.core.mirror_approve import read_screen
from tower_app.features.web.core.mirror_mask import display


def get(pane):
    if not pane:
        return 404, {"state": "missing", "error": "找不到当前会话"}
    text = read_screen(pane["id"], cached=True)
    if text is None:
        return 502, {"state": "unavailable", "error": "CLI当前画面暂不可读，请重试"}
    return 200, {"text": display(text), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "state": "ok"}
