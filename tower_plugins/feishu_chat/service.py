"""飞书只读查询编排：官方 lark-cli 优先，未登录个人账号时自动回退桌面无障碍树与未读角标。"""
import json

from . import cli_client, desktop_reader, logutil


def _text_of_message(msg):
    """把 lark-cli 返回的单条消息压成单行纯文本摘要。"""
    for key in ('content', 'text', 'body'):
        val = msg.get(key)
        if isinstance(val, str) and val.strip():
            raw = val.strip()
            if raw.startswith('{'):
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and parsed.get('text'):
                        return ' '.join(str(parsed['text']).split())[:160]
                except ValueError:
                    pass
            return ' '.join(raw.split())[:160]
        if isinstance(val, dict) and val.get('content'):
            return _text_of_message({'content': val['content']})
    mtype = msg.get('msg_type') or msg.get('type') or '消息'
    return f'[{mtype}]'


def _sender_of(msg):
    sender = msg.get('sender')
    if isinstance(sender, dict):
        return str(sender.get('name') or sender.get('sender_name') or sender.get('id') or '').strip()
    return str(msg.get('sender_name') or sender or '').strip()


def _normalize_chat(chat):
    return dict(
        chat_id=str(chat.get('chat_id') or ''),
        name=str(chat.get('name') or chat.get('chat_name') or '未命名会话').strip(),
        chat_type=str(chat.get('chat_type') or chat.get('chat_mode') or '').strip(),
    )


def _normalize_message(msg):
    return dict(
        message_id=str(msg.get('message_id') or ''),
        chat_id=str(msg.get('chat_id') or ''),
        chat_name=str(msg.get('chat_name') or '').strip(),
        sender=_sender_of(msg),
        text=_text_of_message(msg),
        create_time=str(msg.get('create_time') or msg.get('created_at') or ''),
    )


def status(*, run_id=None):
    rid = run_id or logutil.new_run_id()
    auth = cli_client.auth_status(run_id=rid)
    badge, badge_text = desktop_reader.dock_unread(run_id=rid)
    return dict(
        ok=True,
        unread_badge=badge,
        unread_text=badge_text or '未读红点：未知',
        cli=auth,
        mode='lark_cli' if auth.get('user_ready') else 'desktop_fallback',
    )


def _desktop_fallback(auth_hint, limit=20, *, query='', badge_pair=None, run_id=None):
    badge, badge_text = badge_pair if badge_pair is not None else desktop_reader.dock_unread(run_id=run_id)
    win = desktop_reader.read_window_texts(limit=max(limit * 2, 20), run_id=run_id)
    lines = win.get('lines') or []
    if query:
        key = query.casefold()
        lines = [line for line in lines if key in line.casefold()]
    return dict(
        ok=bool(win.get('ok') or badge is not None),
        source='desktop_fallback',
        unread_badge=badge,
        unread_text=badge_text or '未读红点：未知',
        lines=lines[:limit],
        window_error='' if win.get('ok') else str(win.get('error') or ''),
        auth_hint=auth_hint,
    )


def overview(limit=10, *, include_desktop=True, run_id=None):
    rid = run_id or logutil.new_run_id()
    auth = cli_client.auth_status(run_id=rid)
    badge, badge_text = desktop_reader.dock_unread(run_id=rid)
    if auth.get('user_ready'):
        try:
            chats = [_normalize_chat(c) for c in cli_client.list_chats(limit=limit, identity='user', run_id=rid)]
            return dict(
                ok=True,
                source='lark_cli',
                unread_badge=badge,
                unread_text=badge_text or '未读红点：未知',
                chats=chats,
                auth_hint='',
            )
        except cli_client.FeishuError as exc:
            if not include_desktop:
                return dict(ok=False, source='lark_cli', error=str(exc), unread_badge=badge, unread_text=badge_text)
            return _desktop_fallback(str(exc), limit=limit, badge_pair=(badge, badge_text), run_id=rid)
    if not include_desktop:
        return dict(ok=False, source='lark_cli', error=auth.get('auth_hint') or '未登录', unread_badge=badge, unread_text=badge_text)
    return _desktop_fallback(auth.get('auth_hint') or cli_client.AUTH_HINT, limit=limit, badge_pair=(badge, badge_text), run_id=rid)


def _resolve_chat(target, *, run_id=None):
    target = (target or '').strip()
    if target.startswith('oc_'):
        return dict(chat_id=target, user_id='', name=target, chat_type='')
    if target.startswith('ou_'):
        return dict(chat_id='', user_id=target, name=target, chat_type='p2p')
    try:
        users = cli_client.search_users(target, limit=10, run_id=run_id)
    except cli_client.FeishuError:
        users = []
    low = target.casefold()
    exact_u = [u for u in users if str(u.get('localized_name') or u.get('name') or '').strip().casefold() == low]
    if len(exact_u) > 1:
        chatted = [u for u in exact_u if u.get('has_chatted')]
        picked_u = chatted[0] if chatted else exact_u[0]
    else:
        picked_u = exact_u[0] if len(exact_u) == 1 else (users[0] if len(users) == 1 else None)
    hits = [_normalize_chat(c) for c in cli_client.search_chats(target, limit=10, identity='user', by_name_only=True, run_id=run_id)]
    if not hits:
        recent = [_normalize_chat(c) for c in cli_client.list_chats(limit=30, include_p2p=False, identity='user', run_id=run_id)]
        hits = [c for c in recent if c.get('chat_type') != 'p2p' and low in c['name'].casefold()]
    exact_c = [c for c in hits if c['name'].casefold() == low]
    if exact_c:
        return exact_c[0]
    if picked_u:
        return dict(
            chat_id=str(picked_u.get('p2p_chat_id') or ''),
            user_id=str(picked_u.get('open_id') or ''),
            name=str(picked_u.get('localized_name') or picked_u.get('name') or target),
            chat_type='p2p',
        )
    return hits[0] if hits else None


def chat_messages(target, limit=10, *, run_id=None):
    rid = run_id or logutil.new_run_id()
    auth = cli_client.auth_status(run_id=rid)
    if not auth.get('user_ready'):
        return _desktop_fallback(auth.get('auth_hint') or cli_client.AUTH_HINT, limit=limit, query=target, run_id=rid)
    try:
        chat = _resolve_chat(target, run_id=rid)
        if not chat:
            return dict(ok=False, source='lark_cli', error=f'没找到名为「{target}」的飞书联系人或群聊', messages=[])
        raw_msgs = cli_client.list_messages(
            chat_id=chat.get('chat_id') or '', user_id=chat.get('user_id') or '',
            limit=limit, identity='user', run_id=rid,
        )
        msgs = [_normalize_message(m) for m in raw_msgs]
        return dict(ok=True, source='lark_cli', chat=chat, messages=msgs, auth_hint='')
    except cli_client.FeishuError as exc:
        return _desktop_fallback(str(exc), limit=limit, query=target, run_id=rid)


def search_messages(query, limit=10, *, run_id=None):
    rid = run_id or logutil.new_run_id()
    auth = cli_client.auth_status(run_id=rid)
    if not auth.get('user_ready'):
        return _desktop_fallback(auth.get('auth_hint') or cli_client.AUTH_HINT, limit=limit, query=query, run_id=rid)
    try:
        msgs = [_normalize_message(m) for m in cli_client.search_messages(query, limit=limit, identity='user', run_id=rid)]
        return dict(ok=True, source='lark_cli', query=query, messages=msgs, auth_hint='')
    except cli_client.FeishuError as exc:
        return _desktop_fallback(str(exc), limit=limit, query=query, run_id=rid)


def format_spoken(result, max_items=6):
    """把查询结果整理成适合语音前台转述的简明文本。"""
    parts = []
    if result.get('unread_text'):
        parts.append(result['unread_text'])
    if result.get('source') == 'lark_cli':
        chats = result.get('chats') or []
        msgs = result.get('messages') or []
        if chats:
            names = '、'.join(c['name'] for c in chats[:max_items])
            parts.append(f'最近活跃会话（{len(chats)}个）：{names}')
        if msgs:
            items = [f'{(m["sender"] + "：") if m.get("sender") else ""}{m["text"]}' for m in msgs[:max_items]]
            parts.append('最新消息：' + '；'.join(items))
        elif result.get('error'):
            parts.append(result['error'])
    else:
        lines = result.get('lines') or []
        if lines:
            parts.append('桌面可见内容：' + '；'.join(lines[:max_items]))
        elif result.get('window_error'):
            parts.append(result['window_error'])
        if result.get('auth_hint'):
            parts.append('提示：飞书命令行尚未登录个人账号，当前为桌面只读预览')
    return '；'.join(parts) or '暂未查到飞书信息'
