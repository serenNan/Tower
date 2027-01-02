"""这条会话记录里的身份与恢复参数：只读记录自己写的身份行，不拿「路径存在」当身份。

停放/恢复都会用到：身份对不上就用错会话的记录（等于用错模型）；模型/档位取不到就恢复不回来。
所以这里只认记录内部字段，读不到一律给空值让调用方拒，「未记录」不替用户补默认值。
"""
import os

import tower_app.features.sessions.session_evidence as ev

IDENTITY_HEAD = 512 * 1024   # 身份行在文件头部；只读头部，不整文件读进内存
CAPTURE_TAIL = 2 * 1024 * 1024  # 采集只看尾部：长会话也不整块读，热路径有界


def _head_rows(path, limit=None):
    limit = IDENTITY_HEAD if limit is None else limit  # 调用时取，方便上界被显式替换核验
    try:
        import json
        with open(str(path), 'rb') as f:
            raw = f.read(limit).split(b'\n')
        size = os.path.getsize(str(path))
    except (OSError, TypeError, ValueError):
        return [], False
    rows = []
    for line in raw:
        try:
            got = json.loads(line)
        except ValueError:
            continue
        if isinstance(got, dict):
            rows.append(got)
    return rows, size > limit


def _header(rows, runtime):
    """只从身份行取会话 id：pi 的 session、codex 的 session_meta、claude 带 sessionId 的行。

    不能随便取某一行的 id——pi 每条消息自己也有 id，取错了就是把消息 id 当会话 id。
    """
    for row in rows or []:
        kind = row.get('type')
        payload = ev._payload(row)
        if runtime == 'pi' and kind == 'session':
            return row
        if runtime == 'codex' and kind == 'session_meta':
            return payload or row
        if runtime == 'claude' and isinstance(row.get('sessionId'), str) and row['sessionId'].strip():
            return row
    return {}


def identity(path, runtime=None):
    """记录自己的身份 -> {session, cwd, cwds, runtime, truncated}；读不到就是空值，调用方据此拒。

    只认记录内部写的身份（claude sessionId/cwd、codex session_meta.session_id/cwd、pi session.id/cwd），
    不接受「路径存在」当作身份——恢复时用错会话的记录等于用错模型。
    """
    runtime = runtime or ev.detect_runtime(path) or ''
    rows, cut = _head_rows(path)
    head = _header(rows, runtime)
    session = ''
    for key in ('sessionId', 'session_id', 'id', 'threadId'):
        got = head.get(key)
        if isinstance(got, str) and got.strip():
            session = got.strip()
            break
    cwds = []
    for row in [head] + rows:  # head 里没有 cwd 时再扫同一次读到的行
        cwd = row.get('cwd')
        if isinstance(cwd, str) and cwd.strip() and cwd.strip() not in cwds:
            cwds.append(cwd.strip())
    return {'session': session, 'cwd': (cwds[0] if cwds else ''), 'cwds': cwds,
            'runtime': runtime, 'truncated': cut}


def check_identity(path, session='', cwd='', runtime=''):
    """记录身份必须与调用方实况一致 -> (ok, reason)。缺项一律不一致，不放过。"""
    want_session = str(session or '').strip()
    if not want_session:
        return False, '拿不到调用方自己的会话 id，无法核对记录身份'
    if not str(path or '').strip():
        return False, '解析不到这条会话的记录文件'
    got = identity(path, runtime)
    if not got['session']:
        return False, f'记录里读不出会话 id（{path}），不能确认是这条会话的记录'
    if got['session'] != want_session:
        return False, f'记录身份不一致：记录里是 {got["session"]}，调用方是 {want_session}'
    if str(runtime or '').strip() and got['runtime'] and got['runtime'] != str(runtime).strip():
        return False, f'记录的运行时不一致：记录是 {got["runtime"]}，调用方是 {runtime}'
    want_cwd = str(cwd or '').strip()
    if want_cwd and got['cwds']:
        real = os.path.realpath(want_cwd)
        if not any(os.path.realpath(c) == real for c in got['cwds']):
            return False, f'记录的工作目录不一致：记录里是 {got["cwds"][0]}，调用方是 {want_cwd}'
    return True, ''


def _model_effort_role(rows, runtime):
    """按运行时读真实证据字段 -> (model, effort, role, provider, profile)。

    只认记录里真有的值；取不到就给「未记录/未配置」，调用方据此拒绝恢复，不猜默认值。
    """
    model = effort = role = provider = profile = ''
    for row in rows:
        if row.get('isSidechain'):
            continue
        kind = row.get('type')
        msg = row.get('message') if isinstance(row.get('message'), dict) else {}
        payload = ev._payload(row)
        if runtime == 'claude':
            if kind == 'assistant':
                model = model or str(msg.get('model') or '')
                effort = effort or str(row.get('effort') or '')
            elif kind == 'agent-setting':
                role = role or str(row.get('agentSetting') or '')
            provider = provider or str(row.get('provider') or '')
            profile = profile or str(row.get('profile') or '')
        elif runtime == 'pi':
            if kind == 'model_change':
                provider = provider or str(row.get('provider') or '')
                model = model or str(row.get('modelId') or '')
            elif kind == 'thinking_level_change':
                effort = effort or str(row.get('thinkingLevel') or '')
            profile = profile or str(row.get('profile') or msg.get('profile') or '')
            role = role or str(row.get('agentSetting') or row.get('role') or '')
        elif runtime == 'codex':
            if kind == 'session_meta':
                provider = provider or str(payload.get('model_provider') or '')
                profile = profile or str(payload.get('profile') or '')
            elif kind == 'turn_context':
                model = model or str(payload.get('model') or msg.get('model') or '')
                settings = payload.get('collaboration_mode')
                settings = settings.get('settings') if isinstance(settings, dict) else {}
                effort = effort or str(payload.get('reasoning_effort') or
                                       (settings or {}).get('reasoning_effort') or '')
            profile = profile or str(row.get('profile') or '')
    return model, effort, role, provider, profile


def capture(path, runtime=None, limit=None):
    """停放采集：这次会话真实用的模型/档位/角色/provider/profile。

    model/effort 缺就是「未记录」，role 缺就是「未配置」——恢复侧据此拒绝或按原样传，
    绝不替用户挑一个默认模型顶上。
    """
    rows, _cut = ev._rows(path, CAPTURE_TAIL if limit is None else limit)
    rows = rows or []
    runtime = runtime or ev.detect_runtime(path) or ''
    model, effort, role, provider, profile = _model_effort_role(rows, runtime)
    return {'runtime': runtime, 'model': model or '未记录', 'effort': effort or '未记录',
            'role': role or '未配置', 'provider': provider, 'profile': profile}
