"""enable / disable 编排：MCP 与 CLI 共用。enable 无有效授权时绝不联系 Windows。"""
import time
from . import client, grants


def _summary(grant, now):
    return {'host': grant['host'], 'session_prefix': grant['session_id'][:8],
            'prompt_excerpt': grant['prompt_excerpt'], 'age_s': round(now - grant['created_at'], 1)}


def enable():
    grant = grants.latest()
    if grant is None:
        grants.audit('enable_denied', code='not_authorized')
        return {'ok': False, 'code': 'not_authorized', 'ran': False,
                'reason': '未找到有效的用户授权（5 分钟内、仅一次），请你在对话里说「%s」，'
                          '或回 Windows 窗口勾选。' % grants.ENABLE_PHRASE}
    now = time.time()
    source = _summary(grant, now)
    try:
        value = client.remote_enable(grant['host'], max(0.0, now - grant['created_at']), grant['prompt_sha256'])
    except Exception as error:
        code = getattr(error, 'code', 'offline')
        grants.audit('enable_denied', code=code, grant_source=source)
        return {'ok': False, 'code': code, 'reason': str(error), 'ran': False, 'grant_source': source}
    grants.consume(grant)
    grants.audit('enable', grant_source=source, cpu_percent=value.get('cpu_percent'))
    return {**value, 'ok': True, 'grant_source': source}


def disable(reason=''):
    try:
        current = client.status()
        if not current.get('enabled') and not current.get('active') and not current.get('reservation'):
            grants.audit('disable', code='already_disabled', reason=reason)
            return {'ok': True, 'code': 'already_disabled', 'enabled': False}
    except Exception:
        pass  # 查不到状态就直接尝试关闭，失败由 stop 报
    try:
        value = client.stop(reason)
    except Exception as error:
        grants.audit('disable', code=getattr(error, 'code', 'offline'), reason=reason)
        return {'ok': False, 'code': getattr(error, 'code', 'offline'), 'reason': str(error)}
    grants.audit('disable', code=value.get('code'), reason=reason)
    return {**value, 'ok': value.get('stopped') is True}
