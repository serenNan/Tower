"""Codex 自身技能、线程权限选项和对话历史；不读取 Claude、不修改全局。"""
import os
import re
import time

import tower_plugins.ai_codex.input as ci
import tower_plugins.ai_codex.rpc as rpc
import tower_plugins.ai_codex.history as mirror_codex_history
import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_app.features.web.core.mirror_session_id import UUID_RE

TIMEOUT = 5.0
RESTORE_LABEL = 'Restore conversation'  # 与前端 rwRestored 认的成功标志一致


class Denied(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


class InvalidSkill(ValueError):
    pass


def _run(pane, work, write=False):
    if not isinstance(pane, dict) or pane.get('source') != 'desktop' or pane.get('agent') != 'codex':
        return 403, '只支持独立 Codex 桌面会话'
    sid = pane.get('sid')
    if not isinstance(sid, str) or not re.fullmatch(UUID_RE, sid) or pane.get('id') != 'codex:' + sid:
        return 400, '会话标识无效'
    lock = mirror_draft.pane_lock(pane['id']) if write else None
    if lock and not lock.acquire(blocking=False):
        return 409, '会话正在处理操作，请稍后再试'
    client, written = None, False
    try:
        client = rpc.Client(rpc.socket_path(), time.monotonic() + TIMEOUT)
        thread = client.request('thread/read', dict(threadId=sid, includeTurns=False)).get('thread')
        if not isinstance(thread, dict) or thread.get('id') != sid or not ci.capabilities(thread)['send_supported']:
            raise Denied(403, '无法确认独立主线程的操作权限')
        status = thread.get('status')
        if write and (not isinstance(status, dict) or status.get('type') != 'idle'):
            raise Denied(409, '请等本轮结束后再修改配置或回退对话')
        def commit(method, params):
            nonlocal written
            if method not in ('thread/settings/update', 'thread/revert'):
                raise Denied(403, '不支持这个操作')
            written = True
            return client._request(method, params)
        return work(client, thread, commit)
    except Denied as ex:
        return ex.code, ex.message
    except rpc.Rejected:
        return (409, 'Codex 拒绝了修改，未执行。') if written else (502, '无法读取 Codex 数据。')
    except (OSError, ValueError, TypeError, KeyError):
        return (504, '无法确认修改是否已接受，请在 Codex 查看；不会自动重试。') if written else (502, '暂时无法读取 Codex 数据。')
    finally:
        if client:
            client.close()
        if lock:
            lock.release()


def _cwd(thread):
    value = thread.get('cwd')
    if not isinstance(value, str) or not os.path.isabs(value):
        raise Denied(409, '无法确认当前会话的工作目录')
    return value


def _skills(client, thread):
    cwd = _cwd(thread)
    data = client._request('skills/list', dict(cwds=[cwd], forceReload=False)).get('data')
    if not isinstance(data, list):
        raise ValueError('Invalid Codex skills response')
    items, seen = [], set()
    for entry in data:
        if not isinstance(entry, dict) or entry.get('cwd') != cwd:
            continue
        for skill in entry.get('skills', []):
            if not isinstance(skill, dict) or skill.get('enabled') is not True:
                continue
            name, path = skill.get('name'), skill.get('path')
            if not isinstance(name, str) or not name or not isinstance(path, str) or not path or (name, path) in seen:
                continue
            seen.add((name, path))
            items.append(dict(name=name, path=path, kind='skill', desc=str(skill.get('shortDescription') or skill.get('description') or '')[:500]))
    return items


def skills(pane):
    return _run(pane, lambda c, t, commit: (200, dict(items=_skills(c, t), danger=[])))


def expand_skills(client, thread, inputs):
    """显式 /技能名 来自 Codex enabled 列表；绝对路径等普通文本不改写。"""
    if not inputs or inputs[0].get('type') != 'text':
        return inputs
    match = re.match(r'^/([^/\s]+)(?:\s+(.*))?$', inputs[0].get('text', ''), re.S)
    if not match:
        return inputs
    choices = [s for s in _skills(client, thread) if s['name'] == match[1]]
    if len(choices) != 1:
        raise InvalidSkill('这个 Codex 技能不可用或名称不唯一，请重新选择。')
    skill = choices[0]
    out = [dict(type='skill', name=skill['name'], path=skill['path'])]
    if match[2] and match[2].strip():
        out.append(dict(type='text', text=match[2].strip()))
    return out + inputs[1:]


def _profiles(client, thread):
    rows, cursor, seen = [], None, set()
    for _ in range(4):
        page = client._request('permissionProfile/list', dict(cwd=_cwd(thread), limit=20, cursor=cursor))
        data = page.get('data')
        if not isinstance(data, list) or len(data) > 20:
            raise ValueError('Invalid permission profile page')
        rows.extend(x for x in data if isinstance(x, dict) and isinstance(x.get('id'), str))
        cursor = page.get('nextCursor')
        if not cursor:
            return rows
        if not isinstance(cursor, str) or cursor in seen:
            raise ValueError('Invalid permission cursor')
        seen.add(cursor)
    raise Denied(409, '可选权限配置过多，请在 Codex 中选择')


def mode(pane):
    def read(client, thread, commit):
        profiles = [dict(id=p['id'], label=p.get('description') or p['id'])
                    for p in _profiles(client, thread) if p.get('allowed') is True]
        return 200, dict(kind='codex', mode=None, label='权限配置（当前未知）', profiles=profiles)
    return _run(pane, read)


def set_mode(pane, profile_id):
    if not isinstance(profile_id, str) or not profile_id:
        return 400, '请选择一个明确的权限配置'
    def change(client, thread, commit):
        choices = [p for p in _profiles(client, thread) if p['id'] == profile_id]
        if len(choices) != 1 or choices[0].get('allowed') is not True:
            raise Denied(403, '这个权限配置当前不可选择')
        commit('thread/settings/update', dict(threadId=thread['id'], permissions=profile_id))
        return 202, '已提交本会话权限配置，后续轮生效。'
    return _run(pane, change, write=True)


def set_collaboration(pane, selected):
    if selected not in ('plan', 'default'):
        return 400, '请选择 Codex 的 Plan 或 Default 模式'
    def change(client, thread, commit):
        modes = client._request('collaborationMode/list', {}).get('data')
        if not isinstance(modes, list) or not any(isinstance(x, dict) and x.get('mode') == selected for x in modes):
            raise Denied(403, '服务端当前没有这个协作模式')
        model = thread.get('model')
        if not isinstance(model, str) or not model:
            raise Denied(409, '无法确认当前模型，未修改协作模式')
        # 协议规定 null 选用所选协作模式的内置指令；线程原有指令字段不在本请求中。
        settings = dict(model=model, reasoning_effort=thread.get('reasoningEffort'), developer_instructions=None)
        commit('thread/settings/update', dict(threadId=thread['id'], collaborationMode=dict(mode=selected, settings=settings)))
        return 202, '已提交本会话协作模式，后续轮生效。'
    return _run(pane, change, write=True)


def _turns(client, thread):
    if thread.get('historyMode') != 'paginated' or thread.get('ephemeral') is not False:
        raise Denied(409, '当前会话格式不支持原生历史回退，请在 Codex 中处理')
    result = client.request('thread/turns/list', dict(threadId=thread['id'], limit=20, itemsView='summary', sortDirection='desc'))
    turns = result.get('data')
    if not isinstance(turns, list) or len(turns) > 20:
        raise ValueError('Invalid history page')
    return [t for t in turns if isinstance(t, dict) and isinstance(t.get('id'), str) and t['id'].strip()
            and t.get('status') in ('completed', 'interrupted', 'failed')]


def _turn_text(turn):
    """该轮 user 消息的**原文**（不截断）；没有就返回 ''。列表展示另有 _turn_label 截断。"""
    for item in turn.get('items', [])[:8]:
        if isinstance(item, dict) and item.get('type') == 'userMessage':
            texts = [x.get('text', '') for x in item.get('content', []) if isinstance(x, dict) and isinstance(x.get('text'), str)]
            if texts:
                return ' '.join(texts)
    return ''


def _turn_label(turn):
    text = _turn_text(turn)
    return text[:200] if text else f"轮次 {turn['id']}（{turn.get('status')}）"


def history(pane):
    def read(client, thread, commit):
        items = [dict(id=t['id'], text=_turn_label(t), cur=False) for t in _turns(client, thread)]
        return 200, dict(kind='codex', items=items, up=False, note='最近20轮；仅回退对话，不恢复文件。')
    return _run(pane, read)


def revert(pane, before_turn_id):
    if not isinstance(before_turn_id, str) or not before_turn_id.strip():
        return 400, '请选择确切的历史轮次'
    def change(client, thread, commit):
        turns = _turns(client, thread)
        if sum(t['id'] == before_turn_id for t in turns) != 1:
            raise Denied(409, '目标轮次不属于当前可回退历史，未执行，请刷新后再试')
        original = _turn_text(next(t for t in turns if t['id'] == before_turn_id))
        mirror_codex_history.mark(thread['id'])  # 持久切换先于写入；未知结果也绝不回旧分支。
        try:
            result = commit('thread/revert', dict(threadId=thread['id'], beforeTurnId=before_turn_id))
        finally:
            mirror_codex_history.mark(thread['id'])
        if not isinstance(result.get('thread'), dict) or result['thread'].get('id') != thread['id']:
            raise ValueError('Invalid revert acknowledgement')
        # 成功时带 done/label/原文：前端据此回填并把网页历史剪到这条之前；列表 label 是截断的，不能拿来回填
        return 202, {'done': True, 'label': RESTORE_LABEL, 'id': before_turn_id, 'text': original}
    return _run(pane, change, write=True)
