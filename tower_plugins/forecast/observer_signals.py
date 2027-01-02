"""从本轮公开消息提取脱敏短句、操作类别和用户待拍。"""
import hashlib
import json
import re
from collections import namedtuple
from datetime import datetime

from tower_app.features.web.core import step_rows
from tower_app.features.web.core import mirror_transcript
from tower_app.features.web.home import line_bg, mirror_priority
from tower_plugins.forecast.observer_estimate import dialogue, message_text, short_text

Facts = namedtuple('Facts', 'labels repeated turn request updates failures req_text recent_updates prev_turn ops_total invalid_end ended asks_owner')

TOOLS = {'read': '阅读', 'read_file': '阅读', 'view_file': '阅读', 'grep': '搜索', 'glob': '搜索',
         'edit': '编辑', 'write': '编辑', 'apply_patch': '编辑', 'multiedit': '编辑',
         'write_stdin': '等待命令', 'update_plan': '整理计划'}
TURN_SEARCH, SEARCH_BLOCK = 32 * 1024 * 1024, 1024 * 1024
TURN_MARKS = (b'"user"', b'"task_started"', b'"USER_INPUT"')
SHELL = {'bash', 'shell', 'exec_command', 'local_shell_call', 'run_command'}


def _arguments(args):
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    return args if isinstance(args, dict) else {}


def operation(name, args):
    name = str(name).lower()
    if name not in SHELL:
        return TOOLS.get(name, '调用工具')
    args = _arguments(args)
    cmd = str(args.get('cmd') or args.get('command') or '')
    if re.search(r'\b(pytest|unittest|vitest|jest|npm test|go test|cargo test|tower-test)\b', cmd):
        return '测试'
    if re.search(r'\bapply_patch\b', cmd):
        return '编辑'
    if re.search(r'\b(rg|grep|find|cat|head|tail|sed|ls)\b', cmd):
        return '查阅'
    return '执行命令'


def _public_text(record, payload, blocks):
    references = ('file', 'input_file', 'document', 'image', 'input_image', 'attachment', 'file_reference')
    if (record.get('attachments') or payload.get('attachments')
            or any(part.get('type') in references for part in blocks)):
        return ''
    return message_text(payload.get('content'))


def _events(record, calls):
    payload = record.get('payload') if record.get('type') == 'response_item' else record.get('message')
    if not isinstance(payload, dict):
        return
    kind = payload.get('type')
    if kind in ('function_call', 'custom_tool_call'):
        label = operation(payload.get('name'), payload.get('arguments'))
        if payload.get('call_id') and payload.get('name') in SHELL:
            calls[payload['call_id']] = label
        elif payload.get('call_id') and payload.get('name') == 'write_stdin':
            session = str(_arguments(payload.get('arguments')).get('session_id'))
            calls[payload['call_id']] = calls.pop(('session', session), None)
        yield label
    elif kind == 'function_call_output':
        label = calls.pop(payload.get('call_id'), None)
        output = str(payload.get('output'))[:512]
        running = line_bg.CODEX_RUN.match(output)
        if label and running:
            calls['session', running[1]] = label
        match = re.match(line_bg.CODEX_HEAD + r'Process exited with code (\d+)(?:\n|$)', output)
        if label and match:
            yield match[1] != '0' and not (label == '查阅' and match[1] == '1')
    elif payload.get('role') == 'toolResult':
        yield bool(payload.get('isError'))
    elif (record.get('type') in ('user', 'assistant', 'message') or
          record.get('type') == 'response_item' and kind == 'message'):
        blocks = payload.get('content')
        blocks = [part for part in blocks if isinstance(part, dict)] if isinstance(blocks, list) else []
        if payload.get('role') == 'user' and not any(part.get('type') == 'tool_result' for part in blocks):
            text = _public_text(record, payload, blocks)
            yield ('request', dialogue(text), short_text(text, 100))
        elif payload.get('role') == 'assistant' and payload.get('phase') in (None, 'commentary'):
            text = _public_text(record, payload, blocks)
            yield ('update', dialogue(text), short_text(text, 80))
        for part in blocks:
            if part.get('type') in ('tool_use', 'toolCall'):
                yield operation(part.get('name'), part.get('input') or part.get('arguments'))
            elif part.get('type') == 'tool_result':
                yield bool(part.get('is_error'))


def signals(lines):
    return _signals(lines, 0)[:2]


def read_tail(path, size, trial=False):
    for limit in ((1024,) if trial else (128, 512)):
        lines, complete = mirror_transcript._tail_lines(path, limit * 1024)
        offset = 0 if complete else size - sum(len(line) + 1 for line in lines) + 1
        facts = _signals(lines, offset)
        if facts.turn or complete:
            break
    return facts, lines, offset


def find_turn(path, end):
    """本轮记录超出读尾窗口时从 end 往前分块找最近一条开头；最多翻 32MB，找不到返回 None。"""
    floor, rest = max(0, end - TURN_SEARCH), b''
    with open(path, 'rb') as stream:
        while end > floor:
            start = max(floor, end - SEARCH_BLOCK)
            stream.seek(start)
            lines = (stream.read(end - start) + rest).split(b'\n')
            rest = lines.pop(0) if start else b''  # 块首可能是半行，并进前一块再看
            offset = start + (len(rest) + 1 if start else 0) + sum(len(line) + 1 for line in lines)
            for line in reversed(lines):
                offset -= len(line) + 1
                if b'"tool_result"' in line or not any(mark in line for mark in TURN_MARKS):
                    continue
                facts = _signals([line], offset)
                if facts.turn:
                    return facts
            end = start
    return None


def turn_token(turn):
    return hashlib.sha256(str(turn).encode()).hexdigest()[:20] if turn else ''


def _turn(line, offset, record):
    stamp = record.get('timestamp')
    try:
        started = datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() if isinstance(stamp, str) else None
    except (ValueError, OverflowError, OSError):
        started = None
    raw = line.encode() if isinstance(line, str) else line
    return offset, hashlib.sha256(raw).hexdigest()[:20], started


def _final_reply(record):
    if record.get('type') == 'response_item':
        payload = record.get('payload')
        if isinstance(payload, dict) and payload.get('role') == 'assistant' and payload.get('phase') in ('final', 'final_answer'):
            return message_text(payload.get('content'))
    message = record.get('message')
    if record.get('type') not in ('assistant', 'message') or not isinstance(message, dict) or message.get('role') != 'assistant':
        return None
    content = message.get('content')
    if isinstance(content, list) and any(isinstance(part, dict) and part.get('type') in ('tool_use', 'toolCall') for part in content):
        return None
    text = message_text(content)
    if record['type'] == 'message' or message.get('stop_reason') == 'end_turn' or (text and not message.get('stop_reason')):
        return text


def _agy_step(record, pending):
    if record['source'] == 'MODEL' and record['type'] == 'GENERIC':
        if not pending:
            return None, 0
        failed = str(record.get('status') or '').upper() not in step_rows.OK
        result = {'type': 'tool_result', 'is_error': failed}
        return {'type': 'user', 'message': {'role': 'user', 'content': [result]}}, pending - 1
    normalized = step_rows.normalize([record])
    if not normalized:
        if record['source'] == 'USER_EXPLICIT' and record['type'] == 'USER_INPUT':
            return {'type': 'user', 'timestamp': record.get('created_at'),
                    'message': {'role': 'user', 'content': ''}}, 0
        return None, 0
    step = normalized[0]
    if record.get('attachments'):
        step['attachments'] = True
    if step['type'] == 'user':
        return step, 0
    blocks = step['message']['content']
    return step, sum(part['type'] == 'tool_use' for part in blocks)


def _signals(lines, offset, *, strict=False):
    labels, failures, calls = [], 0, {}
    invalid_end = 0
    pending = 0
    turn = None
    ended = False
    asks_owner = False
    turn_id = None
    request, updates = '其他', []
    req_text, recent, prev_turn = '', [], ''
    for line in lines:
        offset += len(line) + 1
        if not line:
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError('invalid transcript record')
        except ValueError:
            if strict:
                raise
            invalid_end = offset
            continue
        if (record.get('isMeta') or record.get('isSidechain')
                or record.get('isCompactSummary')
                or isinstance(record.get('message'), dict) and record['message'].get('isCompactSummary')
                or 'compact_boundary' in (record.get('type'), record.get('subtype'))):
            continue
        if step_rows.is_record(record):
            record, pending = _agy_step(record, pending)
            if not record:
                continue
        payload = record.get('payload')
        if isinstance(payload, dict) and record.get('type') == 'event_msg':
            kind = payload.get('type')
            if kind == 'task_started':
                prev_turn, req_text, recent = req_text[:60], '', []
                turn_id = payload.get('turn_id')
                turn, ended, asks_owner = _turn(line, offset, record), False, False
                labels, failures, calls, request, updates = [], 0, {}, '其他', []
            elif kind in ('task_complete', 'turn_aborted'):
                if not turn_id or payload.get('turn_id') in (None, turn_id):
                    ended = True
                    if kind == 'turn_aborted':
                        asks_owner = False
            continue
        final = _final_reply(record)
        if final is not None:
            ended = True
            items = mirror_priority.board_status.parse_awaiting(final)
            asks_owner = any(ask['who'] == 'you' for ask in mirror_priority.parse_aw('；'.join(items)))
            continue
        for item in _events(record, calls):
            if record.get('type') in ('assistant', 'message') and isinstance(item, str):
                ended, asks_owner = False, False
            if isinstance(item, tuple) and item[0] == 'request':
                if req_text:
                    prev_turn = req_text[:60]
                req_text, recent = item[2], []
                ended, asks_owner = False, False
                request, updates = item[1], []
                turn = _turn(line, offset, record)
                calls.clear()
                labels, failures = [], 0
            elif isinstance(item, tuple):
                if item[1] != '其他':
                    updates.append(item[1])
                if item[2]:
                    recent.append(item[2])
            elif isinstance(item, bool):
                failures = failures + 1 if item else 0
            else:
                labels.append(item)
    return Facts(labels[-12:], failures >= 3, turn, request, tuple(updates[-5:]), failures,
                 req_text, tuple(recent[-3:]), prev_turn, len(labels), invalid_end, ended, asks_owner)
