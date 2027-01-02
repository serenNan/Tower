"""资格证据：按运行时归一化会话记录，取不到就是不支持/证据不足，不拿单一运行时的判据硬套。"""
import json
import os
import threading
import time

from tower_app.features.sessions.bgtasks import book as bgbook, claude as bgclaude, table as bgtable
from tower_app.features.sessions.bgtasks.claude import stopped_ids

SUPPORTED = ('claude', 'codex', 'pi')
TAIL = 8 * 1024 * 1024  # 判活性只看尾部，按运行时生命周期配对
# 请求快照类行：Claude 把整段历史（含早已完成的工具调用与后台启动串）重放一遍存进去，
# 它们不是这一轮真发生的调用。当真调用照算结果，这些历史调用永远配不上、后台串永远等不到新通知，
# 停放就被误判成「还有未结束的子任务/还有在跑的后台任务」（真事故：#13 只能一次性绕过才发起）。
REPLAY = ('api-request-blob', 'api-request')


def _rows(path, limit=None):
    """尾部行 -> (解析好的行, 是否被截断)；读不到返回 (None, True)。"""
    limit = TAIL if limit is None else limit
    try:
        size = os.path.getsize(str(path))
        with open(str(path), 'rb') as f:
            start = max(0, size - limit)
            f.seek(max(0, start - 1))
            partial = start > 0 and f.read(1) != b'\n'
            f.seek(start)
            raw = f.read(limit).split(b'\n')
            if partial:
                raw = raw[1:]
    except (OSError, TypeError, ValueError):
        return None, True
    out = []
    for line in raw:
        try:
            got = json.loads(line)
        except ValueError:
            if line.strip():
                return None, size > limit
            continue
        if isinstance(got, dict):
            out.append(got)
    return out, size > limit


def _payload(row):
    got = row.get('payload')
    return got if isinstance(got, dict) else {}


def detect_runtime(path):
    """按记录自己的标记判运行时 -> 'claude'|'codex'|'pi'|None。"""
    rows, _ = _rows(path)
    return _kind(rows)


def _kind(rows):
    if not rows:
        return None
    kinds = {r.get('type') for r in rows}
    if 'session' in kinds or 'model_change' in kinds or 'thinking_level_change' in kinds:
        return 'pi'
    if kinds & {'session_meta', 'turn_context', 'response_item', 'event_msg', 'token_usage_record'}:
        return 'codex'
    if 'agent-setting' in kinds or 'agent_listing_delta' in kinds or 'parentUuid' in rows[0]:
        return 'claude'
    # 老记录没有标记：按行形状兜底（claude 顶层 type/message，pi 有 message.role=toolResult）
    if any(isinstance(r.get('message'), dict) and r['message'].get('role') == 'toolResult' for r in rows):
        return 'pi'
    if any(r.get('type') in ('user', 'assistant', 'system') and isinstance(r.get('message'), dict) for r in rows):
        return 'claude'
    return None


def _blocks(row):
    content = (row.get('message') or {}).get('content')
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _call_ids(rows, runtime):
    """-> (发起过的调用 id 集合, 已回的 id 集合, 后台启动 id 集合, 完成通知 id 集合)。"""
    got = {'sent': set(), 'done': set(), 'launched': set(), 'notified': set(), 'turns': ([], []), 'stops': set()}
    reader = {'claude': _claude_calls, 'codex': _codex_calls, 'pi': _pi_calls}.get(runtime)
    for row in rows or []:
        if row.get('isSidechain') or reader is None:
            continue
        if runtime == 'claude' and row.get('type') in REPLAY:
            _notices(row, got)  # 快照行只取完成通知，不参与配对
            continue
        reader(row, got)
    if runtime == 'codex':
        started, finished = got['turns']
        got['launched'] |= set(started) - set(finished)
    return got['sent'], got['done'], got['launched'], got['notified']


def _notices(row, got):
    """完成通知。快照行重放的是整段历史，通知夹在中间，按全文找；平常的行只认真实落点。"""
    replay = row.get('type') in REPLAY
    got['notified'] |= set(bgclaude.ended(_row_text(row)) if replay else bgclaude.notices(row))


def _claude_calls(row, got):
    """claude 一条记录：工具调用/结果配对；后台启动看工具结果，完成看 task-notification 或 TaskStop 的成功结果。"""
    for b in _blocks(row):
        kind = b.get('type')
        if kind == 'tool_use' and b.get('id'):
            got['sent'].add(b['id'])
            if b.get('name') == 'TaskStop':
                got['stops'].add(b['id'])
        elif kind == 'tool_result' and b.get('tool_use_id'):
            got['done'].add(b['tool_use_id'])
            text = _block_text(b)
            if b['tool_use_id'] in got['stops']:
                got['notified'] |= stopped_ids(b, text)
            else:
                task = bgclaude.launch(row.get('toolUseResult'), text, tool_id=b['tool_use_id'])
                got['launched'] |= {task.id} if task else set()
    _notices(row, got)


def _codex_calls(row, got):
    """codex 一条记录：function/custom call 与 output 配对；turn 用 task_started/complete 配对。"""
    p = _payload(row)
    kind = p.get('type')
    if kind in ('function_call', 'custom_tool_call') and p.get('call_id'):
        got['sent'].add(p['call_id'])
    elif kind in ('function_call_output', 'custom_tool_call_output') and p.get('call_id'):
        got['done'].add(p['call_id'])
    if row.get('type') != 'event_msg':
        return
    started, finished = got['turns']
    if kind == 'task_started':
        # 没带 turn_id 的老记录用出现序当键；同一序号的 complete 才对得上
        started.append('turn:%s' % (p.get('turn_id') or '#' + str(len(started))))
    elif kind in ('task_complete', 'turn_aborted'):
        finished.append('turn:%s' % (p.get('turn_id') or '#' + str(len(finished))))


def _pi_calls(row, got):
    """pi 一条记录：toolCall 与 toolResult 按 toolCallId 配对（没有异步派生）。"""
    m = row.get('message') if isinstance(row.get('message'), dict) else {}
    if m.get('role') == 'toolResult' and m.get('toolCallId'):
        got['done'].add(m['toolCallId'])
    for b in _blocks(row):
        if b.get('type') == 'toolCall' and b.get('id'):
            got['sent'].add(b['id'])


def _block_text(b):
    if not isinstance(b, dict):
        return str(b) if isinstance(b, str) else ''
    if isinstance(b.get('text'), str):
        return b['text']
    c = b.get('content')
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return '\n'.join(str(x.get('text') or '') for x in c if isinstance(x, dict))
    return ''


def _row_text(row):
    m = row.get('message') if isinstance(row.get('message'), dict) else {}
    parts = [str(m.get('content') or '')] if isinstance(m.get('content'), str) else []
    parts += [_block_text(b) for b in _blocks(row)]
    return '\n'.join(parts)


def pending_calls(path, runtime=None, rows=None):
    """发起过但没回的调用数；读不到返回 None（不拿 0 冒充已核）。rows 传进来就复用，不重读记录。"""
    if rows is None:
        rows, _ = _rows(path)
    if rows is None:
        return None
    runtime = runtime or detect_runtime(path)
    if runtime not in SUPPORTED:
        return None
    sent, done, _, _ = _call_ids(rows, runtime)
    return len(sent - done)


def _subagents_after(path, park_at):
    d = os.path.join(os.path.splitext(str(path or ''))[0], 'subagents')
    if not os.path.isdir(d):
        return False
    for name in os.listdir(d):
        if not (name.startswith('agent-') and name.endswith('.jsonl')):
            continue
        threshold = time.time() - 300 if park_at is None else park_at
        try:
            if os.path.getmtime(os.path.join(d, name)) >= threshold:
                return True
        except OSError:
            return None
    return False


def background_running(path, runtime=None, limit=None, park_at=None, rows=None, cut=False):
    """是否还有在跑的后台/异步任务 -> True/False/None。

    工具已返回 tool_result 不等于结束：claude 要看后台启动后有没有完成通知，
    codex 要看 turn 是否 complete、后台命令是否退出，pi 没有异步派生的概念（读得到即已知）。
    """
    if rows is None:
        rows, cut = _rows(path, limit if limit is not None else TAIL)
    if not rows:
        return None
    runtime = runtime or detect_runtime(path)
    if runtime not in SUPPORTED:
        return None
    _, _, launched, notified = _call_ids(rows, runtime)
    if launched - notified or _live(_codex_book(rows, runtime)):
        return True
    return _subagents_after(path, park_at)


def _codex_book(rows, runtime):
    """codex 回合结束后命令还能接着跑，回合配对看不出来 -> 后台任务账本；其他运行时返回 None。"""
    return bgtable.from_rows(rows, 'codex') if runtime == 'codex' else None


def _live(book):
    return bool(book and bgbook.running(book, time.time())[0])


_SUMMARY, SUMMARY_MAX, _SUMMARY_LOCK = {}, 64, threading.Lock()


def _summary(path):
    """记录尾部只解析一次，得 (运行时, 读得到, 未回调用数, 有没结束的后台启动, codex 后台任务账本)；文件大小和修改时间都没变就复用。

    只缓存从记录本身算出的结论（很小），和时间、子会话目录有关的判断每次现算。"""
    try:
        st = os.stat(path)
        key = (st.st_size, st.st_mtime_ns)
    except (OSError, TypeError, ValueError):
        key = None
    hit = _SUMMARY.get(path)
    if key is not None and hit and hit[0] == key:
        return hit[1]
    rows, _ = _rows(path, TAIL)
    found = _kind(rows)
    if rows is None or found not in SUPPORTED:
        out = (found, rows is not None, None, None, None)
    else:
        sent, done, launched, notified = _call_ids(rows, found)
        out = (found, True, len(sent - done), bool(launched - notified) if rows else None, _codex_book(rows, found))
    if key is not None:
        with _SUMMARY_LOCK:
            _SUMMARY.pop(path, None)
            _SUMMARY[path] = (key, out)
            while len(_SUMMARY) > SUMMARY_MAX:
                _SUMMARY.pop(next(iter(_SUMMARY)))
    return out


def _notice(runtime, book):
    """没查到在跑的，但也证明不了没有 -> 停放前要告诉用户的一句话；没有疑点返回空串。"""
    if runtime not in bgtable.TOOLS:
        return '这个工具的记录里看不出有没有挂在后台的命令，停放会一起关掉。请先到终端看一眼。'
    lost = bgbook.running(book, time.time())[1] if book else []
    if lost:
        return f'有 {len(lost)} 条后台命令很久没消息，看不出是否还在跑，停放会一起关掉。请先到终端看一眼。'
    return ''


def check(record, park_at=None):
    """资格证据总入口 -> {verdict, reason, runtime, pending_calls, background}，verdict='ok' 时另有 notice。

    verdict='ok' 才允许继续停放；'refuse' 一律带具体原因，且不做任何写操作。
    notice 非空＝能停，但后台有没有命令认不出，发起前要让用户看到。
    """
    record = record or {}
    path = str(record.get('transcript') or '')
    declared = str(record.get('runtime') or '')
    found, rows_ok, pending, open_bg, book = _summary(path)
    if declared and declared not in SUPPORTED:
        return {'verdict': 'refuse', 'reason': f'运行时不支持：{declared}', 'runtime': declared,
                'pending_calls': None, 'background': None}
    if not found:
        return {'verdict': 'refuse', 'reason': '证据不足：拿不到可识别的会话记录（这个运行时不支持或记录不可读）',
                'runtime': declared or '', 'pending_calls': None, 'background': None}
    if declared and declared != found:
        return {'verdict': 'refuse', 'reason': f'运行人不一致：台账写 {declared}，记录是 {found}',
                'runtime': found, 'pending_calls': None, 'background': None}
    if not rows_ok:
        return {'verdict': 'refuse', 'reason': '证据不足：会话记录读不到',
                'runtime': found, 'pending_calls': None, 'background': None}
    background = None if open_bg is None else (True if open_bg or _live(book) else _subagents_after(path, park_at))
    if pending is None or background is None:
        return {'verdict': 'refuse', 'reason': '证据不足：判不了是否还有未结束的子任务（记录读不全或超上限）',
                'runtime': found, 'pending_calls': pending, 'background': background}
    if pending:
        return {'verdict': 'refuse', 'reason': f'还有 {pending} 个未结束的内部子任务', 'runtime': found,
                'pending_calls': pending, 'background': background}
    if background:
        return {'verdict': 'refuse', 'reason': '还有在跑的后台任务或子会话', 'runtime': found,
                'pending_calls': pending, 'background': background}
    return {'verdict': 'ok', 'reason': '', 'runtime': found, 'pending_calls': 0, 'background': False,
            'notice': _notice(found, book)}

# 身份与恢复参数在 park_identity；这里保留同名再导出，调用方和测试不用改 import。
# 用 `from park_identity import *` 会把 identity/capture 固定成一个副本，替换模块属性就抓不住，
# 所以只做模块级别的延迟转发，语义仍是「谁实现谁负责」。
import tower_app.features.sessions.session_identity as _pid


def identity(path, runtime=None):
    return _pid.identity(path, runtime)


def check_identity(path, session='', cwd='', runtime=''):
    return _pid.check_identity(path, session, cwd, runtime)


def capture(path, runtime=None, limit=None):
    return _pid.capture(path, runtime, limit)


def session_paths(session):
    """按会话 id 找 jsonl（claude / codex / pi 三种命名）；找不到返回 []。"""
    import glob
    import re
    sid = re.sub(r'[^0-9A-Za-z-]', '', str(session or ''))
    if not sid:
        return []
    roots = [os.environ.get('TOWER_CLAUDE_PROJECTS') or os.path.expanduser('~/.claude/projects'),
             os.environ.get('TOWER_CODEX_SESSIONS') or
             os.path.join(os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex'), 'sessions'),
             os.environ.get('TOWER_PI_SESSIONS') or os.path.expanduser('~/.pi/agent/sessions')]
    hits = []
    for base in roots:
        hits += glob.glob(f'{base}/*/{sid}.jsonl')
        hits += glob.glob(f'{base}/*/*/*/rollout-*-{sid}.jsonl')
        hits += glob.glob(f'{base}/*/*_{sid}.jsonl')
    return [h for h in hits if os.path.isfile(h)]


def _is_assistant_row(row):
    if row.get('isSidechain'):
        return False
    if row.get('type') == 'assistant':
        return True
    msg = row.get('message') if isinstance(row.get('message'), dict) else {}
    if msg.get('role') == 'assistant':
        return not row.get('isSidechain')
    payload = row.get('payload') if isinstance(row.get('payload'), dict) else {}
    return payload.get('role') == 'assistant' and not row.get('isSidechain')


def _assistant_row_texts(row):
    out = []
    msg = row.get('message') if isinstance(row.get('message'), dict) else {}
    content = msg.get('content')
    if isinstance(content, str):
        out.append(content)
    elif isinstance(content, list):
        for b in content:
            if not isinstance(b, dict):
                continue
            kind = b.get('type')
            if kind in ('tool_result', 'tool_use', 'toolCall', 'input_text'):
                continue
            if kind in ('text', 'output_text') and isinstance(b.get('text'), str):
                out.append(b['text'])
    payload = row.get('payload') if isinstance(row.get('payload'), dict) else {}
    if payload.get('role') == 'assistant':
        for b in payload.get('content') or []:
            if isinstance(b, dict) and isinstance(b.get('text'), str):
                out.append(b['text'])
    return out


def assistant_texts(path, limit=4 * 1024 * 1024):
    """读取会话记录尾部所有非 sidechain 助手正文文本块。"""
    try:
        size = os.path.getsize(str(path))
        with open(str(path), 'rb') as f:
            f.seek(max(0, size - limit))
            raw = f.read().split(b'\n')
    except (OSError, TypeError, ValueError):
        return []
    out = []
    for line in raw:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and _is_assistant_row(row):
            out += _assistant_row_texts(row)
    return out
