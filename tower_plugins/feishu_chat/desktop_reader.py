"""飞书桌面只读兜底：读程序坞未读角标 + 后台无障碍树正文，不抢前台、不截屏、不点击。"""
import re

from tower_plugins.voice.talk.mac import act, apps, screen
from . import logutil

LARK_APP = apps.App('飞书', '/Applications/Lark.app')
CHROME_ROLES = frozenset({'AXMenuBarItem', 'AXMenuBar', 'AXCloseButton', 'AXMinimizeButton', 'AXFullScreenButton', 'AXZoomButton'})
UI_NOISE = frozenset({'消息', '云文档', '工作台', '日历', '通讯录', '视频会议', '邮件', '任务', '搜索', '筛选', '新建', '更多', '飞书'})
MAX_ELEMENTS = 800
TIMEOUT_MS = 3000


def dock_unread(*, run_id=None):
    """读取飞书程序坞未读角标；返回 (原始角标值或None, 可读文案)。"""
    rid = run_id or logutil.new_run_id()
    raw = screen.badge(LARK_APP)
    text = screen.badge_text(raw)
    logutil.record(rid, 'desktop:dock_badge', 0 if raw is not None else 1, 'found' if raw is not None else 'missing')
    return raw, text


def _clean_text(value):
    return re.sub(r'\s+', ' ', str(value or '').replace('\u200b', '')).strip()


def _extract_lines(state, limit=30):
    rows = (state.get('elements') or []) + (state.get('observations') or [])
    seen, lines = set(), []
    for node in rows:
        role = node.get('role') or ''
        if role in CHROME_ROLES:
            continue
        for key in ('label', 'value', 'title'):
            text = _clean_text(node.get(key))
            if not text or text in UI_NOISE or len(text) <= 1 or text in seen:
                continue
            seen.add(text)
            lines.append(text[:160])
            if len(lines) >= limit:
                return lines
    return lines


def read_window_texts(limit=30, *, run_id=None):
    """后台读取飞书窗口无障碍树中的可见文本（会话列表与当前聊天内容），绝不激活窗口。"""
    rid = run_id or logutil.new_run_id()
    try:
        where = screen.window(LARK_APP)
        state = act.tool(
            'get_window_state',
            '看不清飞书窗口里的内容',
            screen.READ_S,
            pid=where.pid,
            window_id=where.id,
            session=screen.SESSION,
            include_screenshot=False,
            tree_format='elements',
            max_elements=MAX_ELEMENTS,
            timeout_ms=TIMEOUT_MS,
        )
    except act.Failed as exc:
        logutil.record(rid, 'desktop:window_ax', 1, type(exc).__name__)
        return dict(ok=False, error=str(exc), lines=[], truncated=False)
    lines = _extract_lines(state, limit=limit)
    logutil.record(rid, 'desktop:window_ax', 0, f'lines={len(lines)}')
    return dict(ok=True, lines=lines, truncated=bool(state.get('truncated')))
