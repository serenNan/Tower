"""微信安全只读：读程序坞未读红点 + 后台窗口本地 Vision OCR（不抢前台、不点击、不拆库、不留截图）。"""
from tower_plugins.voice.talk.mac import act, apps, screen, vision
from . import logutil

WECHAT_APP = apps.App('微信', '/Applications/WeChat.app')
UI_NOISE = frozenset({'搜索', '微信', '发送', '发送(S)', '聊天信息', '折叠的群聊'})
ICON_BAR_RATIO = 0.08
SIDEBAR_RATIO = 0.36
ROW_TOLERANCE_PX = 16


def dock_unread(*, run_id=None):
    """读微信程序坞未读角标：不碰窗口、不截屏。返回 (原始角标值或None, 可读文案)。"""
    rid = run_id or logutil.new_run_id()
    raw = screen.badge(WECHAT_APP)
    text = screen.badge_text(raw)
    logutil.record(rid, 'wechat:dock_badge', 0 if raw is not None else 1, 'found' if raw is not None else 'missing')
    return raw, text


def _group_rows(hits, limit=20):
    rows = []
    for hit in sorted(hits, key=lambda one: (one.y, one.x)):
        if rows and abs(hit.y - rows[-1][0]) <= ROW_TOLERANCE_PX:
            rows[-1][1].append(hit)
        else:
            rows.append([hit.y, [hit]])
    lines, seen = [], set()
    for _, items in rows:
        line = ' '.join(one.text.strip() for one in sorted(items, key=lambda one: one.x) if one.text.strip())
        if not line or line in UI_NOISE or line in seen:
            continue
        seen.add(line)
        lines.append(line[:140])
        if len(lines) >= limit:
            break
    return lines


def split_window_hits(hits, *, limit=12):
    """按窗口水平比例将 OCR 词块分成左侧会话列表与右侧当前聊天区（自动适配 1x/2x 分辨率）。"""
    if not hits:
        return [], []
    max_x = max(max(one.x + one.w / 2.0, one.x) for one in hits) or 1.0
    left_min = max_x * ICON_BAR_RATIO
    split_x = max_x * SIDEBAR_RATIO
    left_hits = [one for one in hits if left_min <= one.x < split_x]
    right_hits = [one for one in hits if one.x >= split_x]
    return _group_rows(left_hits, limit=limit), _group_rows(right_hits, limit=limit)


def status(*, run_id=None):
    rid = run_id or logutil.new_run_id()
    badge, badge_text = dock_unread(run_id=rid)
    window_open = False
    try:
        screen.window(WECHAT_APP)
        window_open = True
    except act.Failed:
        window_open = False
    logutil.record(rid, 'wechat:status', 0, f'window_open={int(window_open)}')
    return dict(
        ok=True,
        unread_badge=badge,
        unread_text=badge_text or '未读红点：未知',
        window_open=window_open,
    )


def overview(query='', limit=12, *, run_id=None):
    """只读查看微信未读角标 + 当前后台窗口的左侧会话预览与右侧聊天内容。"""
    rid = run_id or logutil.new_run_id()
    badge, badge_text = dock_unread(run_id=rid)
    try:
        where = screen.window(WECHAT_APP)
        hits = vision.read(where)
    except act.Failed as exc:
        logutil.record(rid, 'wechat:vision_ocr', 1, type(exc).__name__)
        return dict(
            ok=badge is not None,
            source='dock_badge',
            unread_badge=badge,
            unread_text=badge_text or '未读红点：未知',
            sidebar_lines=[],
            chat_lines=[],
            matched_lines=[],
            window_note=str(exc) or '微信窗口未打开或已最小化，当前仅能查到未读红点',
        )
    sidebar, chat = split_window_hits(hits, limit=limit)
    q = (query or '').strip()
    matched = []
    if q:
        low = q.casefold()
        matched = [line for line in (*sidebar, *chat) if low in line.casefold()][:limit]
    logutil.record(rid, 'wechat:vision_ocr', 0, f'hits={len(hits)} left={len(sidebar)} right={len(chat)}')
    return dict(
        ok=True,
        source='vision_ocr',
        unread_badge=badge,
        unread_text=badge_text or '未读红点：未知',
        sidebar_lines=sidebar,
        chat_lines=chat,
        matched_lines=matched,
        window_note='',
    )


def format_spoken(result, max_items=6):
    """整理成适合语音前台转述的简明中文。"""
    parts = []
    if result.get('unread_text'):
        parts.append('微信' + result['unread_text'])
    matched = result.get('matched_lines') or []
    sidebar = result.get('sidebar_lines') or []
    chat = result.get('chat_lines') or []
    if matched:
        parts.append('匹配到的可见内容：' + '；'.join(matched[:max_items]))
    else:
        if sidebar:
            parts.append('左侧会话预览：' + '；'.join(sidebar[:max_items]))
        if chat:
            parts.append('当前聊天内容：' + '；'.join(chat[:max_items]))
    if result.get('window_note'):
        parts.append(result['window_note'])
    return '；'.join(parts) or '暂未读到微信信息'
