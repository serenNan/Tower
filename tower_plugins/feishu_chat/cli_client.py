"""官方 lark-cli 只读封装：硬白名单限制仅调用只读子命令，严禁发送/回复/修改/删除。"""
import json
import os
import shlex
import shutil
import subprocess

from . import logutil

ALLOWED_READONLY = frozenset({
    ('auth', 'status'),
    ('whoami',),
    ('contact', '+search-user'),
    ('im', '+chat-list'),
    ('im', '+chat-search'),
    ('im', '+chat-messages-list'),
    ('im', '+messages-search'),
    ('im', '+messages-read-status'),
})
ALLOWED_WRITE = frozenset({
    ('im', '+messages-send'),
    ('im', '+messages-reply'),
})
DEFAULT_TIMEOUT_S = 15
SEND_AS_USER_SCOPE = 'im:message.send_as_user'
AUTH_HINT = '飞书官方命令行未登录个人账号，请在终端运行 `npx -y @larksuite/cli auth login --recommend` 完成授权'
SEND_SCOPE_HINT = '飞书个人账号缺少发消息授权，请在终端运行 `npx -y @larksuite/cli auth login --scope "im:message.send_as_user"` 补齐权限'


class FeishuError(RuntimeError):
    """飞书只读查询失败。"""


def _command_prefix():
    custom = os.getenv('TOWER_LARK_CLI', '').strip()
    if custom:
        return shlex.split(custom)
    found = shutil.which('lark-cli')
    if found:
        return [found]
    npx = shutil.which('npx')
    if npx:
        return [npx, '-y', '@larksuite/cli']
    raise FeishuError('未找到 lark-cli 或 npx')


def _validate_readonly(subcmd):
    key = tuple(subcmd)
    if key not in ALLOWED_READONLY:
        raise FeishuError(f'拒绝非只读飞书命令: {" ".join(key)}')


def _validate_write(subcmd):
    key = tuple(subcmd)
    if key not in ALLOWED_WRITE:
        raise FeishuError(f'拒绝未授权的飞书写命令: {" ".join(key)}')


def _parse_json(stdout):
    text = (stdout or '').strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        start = text.find('{')
        if start >= 0:
            try:
                return json.loads(text[start:])
            except ValueError:
                pass
    raise FeishuError('lark-cli 返回非 JSON 内容')


def _redact_stderr(stderr):
    """日志只留脱敏后的简短错误码/类型，防止上游报错回显令牌、ID 或消息原文。"""
    import re
    head = ' '.join((stderr or '').splitlines()[:2])[:120]
    head = re.sub(r'\b(?:cli|ou|oc|om|u|t)-[A-Za-z0-9_-]{4,}\b|\b(?:cli|ou|oc|om)_[A-Za-z0-9_-]{4,}\b', '[ID]', head)
    head = re.sub(r'(?i)(token|secret|authorization)\s*[:=]\s*\S+', r'\1=[REDACTED]', head)
    return head


def _extract_cli_error(proc):
    """从 lark-cli 失败输出中提取人类可读原因（优先识别缺权限），并做脱敏。"""
    for stream in (proc.stderr, proc.stdout):
        text = (stream or '').strip()
        start = text.find('{')
        if start < 0:
            continue
        try:
            payload = json.loads(text[start:])
        except ValueError:
            continue
        err = payload.get('error') if isinstance(payload, dict) else None
        if isinstance(err, dict):
            if err.get('subtype') == 'missing_scope':
                missing = ', '.join(str(s) for s in (err.get('missing_scopes') or ()))
                if SEND_AS_USER_SCOPE in missing:
                    return '飞书个人账号缺少发消息权限，请先补授权'
                return f'飞书账号缺少权限（{missing or "未授权"}），请先补授权'
            msg = _redact_stderr(str(err.get('message') or ''))
            if msg:
                return msg[:80]
        elif isinstance(err, str) and err.strip():
            return _redact_stderr(err)[:80]
    return f'lark-cli 退出码 {proc.returncode}'


def _exec_cli(subcmd, flags, *, timeout=DEFAULT_TIMEOUT_S, run_id=None):
    rid = run_id or logutil.new_run_id()
    cmd = [*_command_prefix(), *subcmd, *flags]
    step = 'lark:' + ' '.join(subcmd)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        logutil.record(rid, step, -1, type(exc).__name__)
        raise FeishuError(f'执行飞书命令失败: {type(exc).__name__}') from exc
    if proc.returncode != 0:
        reason = _extract_cli_error(proc)
        log_detail = _redact_stderr(proc.stderr) if reason.startswith('lark-cli 退出码') else _redact_stderr(reason)
        logutil.record(rid, step, proc.returncode, log_detail)
        raise FeishuError(reason)
    logutil.record(rid, step, 0, '')
    data = _parse_json(proc.stdout)
    if isinstance(data, dict) and data.get('ok') is False:
        err = data.get('error') or data.get('message') or 'unknown'
        raise FeishuError(f'lark-cli 返回失败: {str(err)[:80]}')
    return data if isinstance(data, dict) else {'data': data}


def run_readonly(subcmd, flags=(), *, timeout=DEFAULT_TIMEOUT_S, run_id=None):
    """执行白名单内的 lark-cli 只读命令并返回解析后的 dict。"""
    _validate_readonly(subcmd)
    return _exec_cli(subcmd, flags, timeout=timeout, run_id=run_id)


def run_write(subcmd, flags=(), *, confirmed=False, dry_run=False, timeout=DEFAULT_TIMEOUT_S, run_id=None):
    """执行白名单内的 lark-cli 发送/回复命令；非 dry_run 必须显式 confirmed=True。"""
    _validate_write(subcmd)
    if not confirmed and not dry_run:
        raise FeishuError('飞书发送操作必须经用户确认后才能执行')
    full_flags = [*flags, '--dry-run'] if dry_run and '--dry-run' not in flags else list(flags)
    return _exec_cli(subcmd, full_flags, timeout=timeout, run_id=run_id)


def auth_status(*, run_id=None):
    """检查 lark-cli 安装与 user/bot 登录状态，不暴露令牌和账号细节。"""
    rid = run_id or logutil.new_run_id()
    try:
        raw = run_readonly(('auth', 'status'), timeout=10, run_id=rid)
    except FeishuError as exc:
        return dict(installed=False, user_ready=False, bot_ready=False, reason=str(exc), auth_hint=AUTH_HINT)
    ids = raw.get('identities') or {}
    user = ids.get('user') or {}
    bot = ids.get('bot') or {}
    user_ready = bool(user.get('available')) or user.get('status') == 'ready'
    bot_ready = bool(bot.get('available')) or bot.get('status') == 'ready'
    scope_str = str(user.get('scope') or '')
    scopes = scope_str.split()
    can_send_as_user = user_ready and (SEND_AS_USER_SCOPE in scopes if scope_str else True)
    return dict(
        installed=True,
        brand=str(raw.get('brand') or 'feishu'),
        user_ready=user_ready,
        bot_ready=bot_ready,
        can_send_as_user=can_send_as_user,
        user_status=str(user.get('status') or 'missing'),
        auth_hint='' if user_ready else AUTH_HINT,
        send_scope_hint='' if can_send_as_user else SEND_SCOPE_HINT,
    )


def list_chats(limit=10, *, include_p2p=True, exclude_muted=False, identity='user', run_id=None):
    flags = ['--as', identity, '--sort', 'active_time', '--page-size', str(max(1, min(limit, 50))), '--format', 'json']
    if include_p2p and identity == 'user':
        flags.extend(['--types', 'p2p,group'])
    if exclude_muted and identity == 'user':
        flags.append('--exclude-muted')
    raw = run_readonly(('im', '+chat-list'), flags, run_id=run_id)
    data = raw.get('data') or {}
    return list(data.get('chats') or data.get('items') or [])


def search_chats(query, limit=10, *, identity='user', by_name_only=False, run_id=None):
    flags = ['--as', identity, f'--query={query}', '--page-size', str(max(1, min(limit, 50))), '--format', 'json']
    if by_name_only:
        flags.append('--disable-search-by-user')
    raw = run_readonly(('im', '+chat-search'), flags, run_id=run_id)
    data = raw.get('data') or {}
    return list(data.get('chats') or data.get('items') or [])


def search_users(query, limit=10, *, has_chatted=False, run_id=None):
    """按姓名或关键词搜索飞书联系人（仅支持本人身份）。"""
    flags = ['--as', 'user', f'--query={query}', '--page-size', str(max(1, min(limit, 30))), '--format', 'json']
    if has_chatted:
        flags.append('--has-chatted')
    raw = run_readonly(('contact', '+search-user'), flags, run_id=run_id)
    data = raw.get('data') or {}
    return list(data.get('users') or data.get('items') or [])


def list_messages(chat_id='', limit=10, *, user_id='', identity='user', run_id=None):
    target_flag = f'--chat-id={chat_id}' if chat_id else f'--user-id={user_id}'
    if not chat_id and not user_id:
        raise FeishuError('查询消息缺少 chat_id 或 user_id')
    flags = [
        '--as', identity, target_flag, '--order', 'desc',
        '--page-size', str(max(1, min(limit, 50))), '--no-reactions', '--format', 'json',
    ]
    raw = run_readonly(('im', '+chat-messages-list'), flags, run_id=run_id)
    data = raw.get('data') or {}
    return list(data.get('messages') or data.get('items') or [])


def search_messages(query, limit=10, *, identity='user', run_id=None):
    flags = [
        '--as', identity, f'--query={query}',
        '--page-size', str(max(1, min(limit, 50))), '--no-reactions', '--format', 'json',
    ]
    raw = run_readonly(('im', '+messages-search'), flags, run_id=run_id)
    data = raw.get('data') or {}
    return list(data.get('messages') or data.get('items') or [])


def send_message(target_id, text, *, target_kind='chat_id', idempotency_key, identity='user', confirmed=False, dry_run=False, run_id=None):
    if target_kind not in ('chat_id', 'user_id'):
        raise FeishuError('发送目标类型仅支持 chat_id 或 user_id')
    if not str(text or '').strip():
        raise FeishuError('发送内容不能为空')
    if not str(idempotency_key or '').strip():
        raise FeishuError('缺少防重发幂等键')
    flag_name = '--chat-id' if target_kind == 'chat_id' else '--user-id'
    flags = [
        '--as', identity,
        f'{flag_name}={target_id}',
        f'--text={text}',
        f'--idempotency-key={str(idempotency_key)[:50]}',
        '--format', 'json',
    ]
    return run_write(('im', '+messages-send'), flags, confirmed=confirmed, dry_run=dry_run, run_id=run_id)


def reply_message(message_id, text, *, idempotency_key, identity='user', confirmed=False, dry_run=False, run_id=None):
    if not str(text or '').strip():
        raise FeishuError('回复内容不能为空')
    if not str(idempotency_key or '').strip():
        raise FeishuError('缺少防重发幂等键')
    flags = [
        '--as', identity,
        f'--message-id={message_id}',
        f'--text={text}',
        f'--idempotency-key={str(idempotency_key)[:50]}',
        '--format', 'json',
    ]
    return run_write(('im', '+messages-reply'), flags, confirmed=confirmed, dry_run=dry_run, run_id=run_id)
