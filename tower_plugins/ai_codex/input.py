"""独立桌面 Codex 的输入、运行中追加与精确停止；写后未知绝不重试。"""
import re
import time
import uuid

import tower_plugins.ai_codex.rpc as rpc
import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_app.features.web.core.mirror_session_id import UUID_RE

TIMEOUT, MAX_TEXT = 5.0, 4000
UNKNOWN = '无法确认操作是否已接受，请先到 Codex 检查；不会自动重试。'


def capabilities(thread):
    source = thread.get('source')
    native = (thread.get('parentThreadId') is not None or source in ('subAgent', 'subagent') or
              (isinstance(source, dict) and any(k in source for k in ('subAgent', 'subagent'))))
    supported = thread.get('canAcceptDirectInput') is True and not native
    state = thread.get('status')
    state = state if isinstance(state, dict) else {}
    active = state.get('type') == 'active'
    idle = state.get('type') == 'idle' and not state.get('activeFlags')
    append = active and isinstance(state.get('activeFlags'), list) and not state['activeFlags']
    allowed = supported and (idle or append)
    reason = '' if allowed else ('Codex 正在等待确认或尚未就绪，请在原 App 处理后再发送。' if supported else
                                           '此会话不支持直接输入，请在 Codex 中操作。')
    return dict(send_supported=supported, can_send=bool(allowed), send_reason=reason,
                send_mode='append' if active else 'start', can_stop=bool(supported and active), can_attach=supported)


def send(pane, text, files=()):
    if not isinstance(text, str) or (not text.strip() and not files) or len(text) > MAX_TEXT:
        return 400, f'消息为空或超过 {MAX_TEXT} 字'
    if files:
        from tower_plugins.ai_codex.files import inputs as file_inputs
        try:
            inputs = file_inputs(pane, text.strip(), files)
        except ValueError as ex:
            return 400, str(ex)
    else:
        inputs = [dict(type='text', text=text.strip())]
    return _run(pane, inputs)


def stop(pane):
    return _run(pane, None)


def _run(pane, inputs):
    if not isinstance(pane, dict) or pane.get('source') != 'desktop' or pane.get('agent') != 'codex':
        return 403, '只支持独立 Codex 桌面会话'
    sid = pane.get('sid')
    if not isinstance(sid, str) or not re.fullmatch(UUID_RE, sid) or pane.get('id') != 'codex:' + sid:
        return 400, '会话标识无效，未执行'
    lock = mirror_draft.pane_lock(pane['id'])
    if not lock.acquire(blocking=False):
        return 409, '这个会话正在处理操作，请勿重复点击'
    try:
        return _perform(pane, inputs)
    finally:
        lock.release()


def _perform(pane, inputs):
    sid = pane['sid']
    client, submitted = None, False
    try:
        client = rpc.Client(rpc.socket_path(), time.monotonic() + TIMEOUT)
        thread = client.request('thread/read', {'threadId': sid, 'includeTurns': False}).get('thread')
        if not isinstance(thread, dict) or thread.get('id') != sid:
            return 403, '会话身份已变化，未发送'
        capability = capabilities(thread)
        if not capability['send_supported']:
            return 403, capability['send_reason']
        if inputs is None and not capability['can_stop']:
            return 409, '没有可停止的活动轮，未执行'
        if inputs is not None and not capability['can_send']:
            return 409, capability['send_reason']
        if inputs is not None:
            from tower_plugins.ai_codex.features import expand_skills, InvalidSkill
            try:
                inputs = expand_skills(client, thread, inputs)
            except InvalidSkill as error:
                return 400, str(error)
        turn_id = rpc.active_turn(client, sid) if capability['send_mode'] == 'append' else None
        if capability['send_mode'] == 'append' and not turn_id:
            return 409, '活动轮已变化，未执行，请刷新后再试'
        submitted = True
        return _write(client, pane, turn_id, inputs)
    except rpc.Rejected:
        return (409, 'Codex 拒绝了操作，未执行，请检查会话状态。') if submitted else (502, '无法核验 Codex 会话，未执行。')
    except (OSError, ValueError, TypeError, KeyError):
        return (504, UNKNOWN) if submitted else (502, '暂时无法连接或核验 Codex 会话，未发送或执行。')
    finally:
        if client and not getattr(client, 'owned_handoff', False):
            client.close()


def _write(client, pane, turn_id, inputs):
    sid = pane['sid']
    if inputs is None:
        client.interrupt_turn(sid, turn_id)
        return 202, '已请求停止，等待状态更新'
    message_id = str(uuid.uuid4())
    if turn_id:
        reply = client.steer_turn(sid, turn_id, inputs, message_id)
        return (202, '已追加') if reply.get('turnId') == turn_id else (504, UNKNOWN)
    reply = client.start_turn(sid, inputs, message_id)
    turn = reply.get('turn')
    if not isinstance(turn, dict) or not isinstance(turn.get('id'), str) or not turn['id'].strip():
        return 504, UNKNOWN
    from tower_plugins.ai_codex.owned import adopt
    if not adopt(pane, client, turn['id']):
        return 504, '消息可能已接收，但无法保持审批连接，请到 Codex 检查；不会自动重发。'
    return 202, '已提交'
