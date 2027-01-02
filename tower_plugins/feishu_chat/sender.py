"""飞书安全发送：默认本人身份、强防歧义、每次必经确认并附防重发幂等键。"""
import uuid

from . import cli_client, logutil, service


def new_idempotency_key():
    return f'tower-{uuid.uuid4().hex[:16]}'


def _identity_ready(auth, identity):
    if identity == 'bot':
        return bool(auth.get('bot_ready')), '飞书机器人身份未就绪'
    if not auth.get('user_ready'):
        return False, auth.get('auth_hint') or cli_client.AUTH_HINT
    if auth.get('can_send_as_user') is False:
        return False, auth.get('send_scope_hint') or cli_client.SEND_SCOPE_HINT
    return True, ''


def _normalize_user(user):
    name = str(user.get('localized_name') or user.get('name') or '').strip()
    open_id = str(user.get('open_id') or '').strip()
    p2p_id = str(user.get('p2p_chat_id') or '').strip()
    dept = str(user.get('department') or '').strip()
    return dict(
        target_kind='chat_id' if p2p_id else 'user_id',
        target_id=p2p_id or open_id,
        open_id=open_id,
        name=name or open_id,
        dept=dept,
        has_chatted=bool(user.get('has_chatted')),
        label=f'{name}（联系人{("·" + dept) if dept else ""}）' if name else open_id,
    )


def _match_users(raw, *, identity, run_id):
    if identity != 'user':
        return []
    try:
        rows = cli_client.search_users(raw, limit=10, run_id=run_id)
    except cli_client.FeishuError:
        return []
    users = [_normalize_user(u) for u in rows]
    users = [u for u in users if u['target_id']]
    dedup = list({u['open_id'] or u['target_id']: u for u in users}.values())
    exact = [u for u in dedup if u['name'].casefold() == raw.casefold()]
    return exact if exact else dedup


def _match_chats(raw, *, identity, run_id):
    hits = [service._normalize_chat(c) for c in cli_client.search_chats(raw, limit=10, identity=identity, by_name_only=True, run_id=run_id)]
    if not hits:
        recent = [service._normalize_chat(c) for c in cli_client.list_chats(limit=30, include_p2p=False, identity=identity, run_id=run_id)]
        low = raw.casefold()
        hits = [c for c in recent if c.get('chat_type') != 'p2p' and low in c['name'].casefold()]
    dedup = list({c['chat_id']: c for c in hits if c.get('chat_id') and c.get('chat_type') != 'p2p'}.values())
    return [dict(target_kind='chat_id', target_id=c['chat_id'], name=c['name'], label=f'{c["name"]}（群聊）') for c in dedup]


def resolve_target(target, *, identity='user', run_id=None):
    """把目标解析成唯一的 (target_kind, target_id, display_name)；同时支持飞书联系人与群聊，命中多个则拒绝猜测。"""
    raw = (target or '').strip()
    if not raw:
        return dict(ok=False, error='请说明要发给哪个飞书群或联系人')
    if raw.startswith('oc_'):
        return dict(ok=True, target_kind='chat_id', target_id=raw, name=raw)
    if raw.startswith('ou_'):
        return dict(ok=True, target_kind='user_id', target_id=raw, name=raw)
    if raw.startswith('om_'):
        return dict(ok=True, target_kind='message_id', target_id=raw, name=raw)
    users = _match_users(raw, identity=identity, run_id=run_id)
    chats = _match_chats(raw, identity=identity, run_id=run_id)
    low = raw.casefold()
    exact_u = [u for u in users if u['name'].casefold() == low]
    exact_c = [c for c in chats if c['name'].casefold() == low]
    if len(exact_u) == 1 and not exact_c:
        chosen = exact_u[0]
        return dict(ok=True, target_kind=chosen['target_kind'], target_id=chosen['target_id'], name=chosen['name'])
    if len(exact_c) == 1 and not exact_u:
        chosen = exact_c[0]
        return dict(ok=True, target_kind='chat_id', target_id=chosen['target_id'], name=chosen['name'])
    raw_pool = (exact_u + exact_c) if (exact_u or exact_c) else (users + chats)
    pool = list({c['target_id']: c for c in raw_pool if c.get('target_id')}.values())
    if not pool:
        return dict(ok=False, error=f'没找到名为「{raw}」的飞书联系人或群聊')
    if len(pool) == 1:
        chosen = pool[0]
        return dict(ok=True, target_kind=chosen['target_kind'], target_id=chosen['target_id'], name=chosen['name'])
    names = '、'.join(c['label'] for c in pool[:5])
    return dict(ok=False, ambiguous=True, candidates=pool[:5], error=f'找到多个飞书对象（{names}），请说清楚发给哪一个')


def prepare_send(target, text, *, identity='user', reply=False, run_id=None):
    """准备发送草案并生成确认文案；绝不在此步骤直接发出消息。"""
    rid = run_id or logutil.new_run_id()
    body = (text or '').strip()
    if not body:
        return dict(ok=False, error='发送内容不能为空')
    if identity not in ('user', 'bot'):
        return dict(ok=False, error='发送身份仅支持 user 或 bot')
    auth = cli_client.auth_status(run_id=rid)
    ready, reason = _identity_ready(auth, identity)
    if not ready:
        return dict(ok=False, auth_needed=True, error=reason)
    try:
        if reply:
            mid = (target or '').strip()
            if not mid.startswith('om_'):
                return dict(ok=False, error='回复消息需要以 om_ 开头的消息编号')
            resolved = dict(ok=True, target_kind='message_id', target_id=mid, name=mid)
        else:
            resolved = resolve_target(target, identity=identity, run_id=rid)
    except cli_client.FeishuError as exc:
        return dict(ok=False, error=str(exc))
    if not resolved.get('ok'):
        return resolved
    idem = new_idempotency_key()
    who_label = '机器人身份' if identity == 'bot' else '你的飞书账号'
    action_label = '回复飞书消息' if resolved['target_kind'] == 'message_id' else f'给飞书「{resolved["name"]}」发送'
    preview = body if len(body) <= 80 else body[:80] + '…'
    prompt = f'要用{who_label}{action_label}：{preview}，确认发送吗？'
    logutil.record(rid, 'feishu:prepare_send', 0, f'kind={resolved["target_kind"]} as={identity}')
    return dict(
        ok=True,
        needs_confirm=True,
        target_kind=resolved['target_kind'],
        target_id=resolved['target_id'],
        name=resolved['name'],
        text=body,
        identity=identity,
        idempotency_key=idem,
        confirm_prompt=prompt,
    )


def execute_send(*, target_kind, target_id, text, idempotency_key, identity='user', confirmed=False, dry_run=False, run_id=None):
    """在用户显式确认后执行发送；未确认直接拒绝。"""
    rid = run_id or logutil.new_run_id()
    if not confirmed and not dry_run:
        return dict(ok=False, error='未收到用户确认，已取消发送')
    try:
        if target_kind == 'message_id':
            raw = cli_client.reply_message(
                target_id, text, idempotency_key=idempotency_key,
                identity=identity, confirmed=confirmed, dry_run=dry_run, run_id=rid,
            )
        else:
            raw = cli_client.send_message(
                target_id, text, target_kind=target_kind, idempotency_key=idempotency_key,
                identity=identity, confirmed=confirmed, dry_run=dry_run, run_id=rid,
            )
    except cli_client.FeishuError as exc:
        return dict(ok=False, error=str(exc))
    data = raw.get('data') or {}
    return dict(
        ok=True,
        dry_run=bool(dry_run),
        message_id=str(data.get('message_id') or ''),
        idempotency_key=idempotency_key,
    )
