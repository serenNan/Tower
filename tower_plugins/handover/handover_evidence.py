"""一键接管的资格证据：这条会话现在能不能被接管、接管后用什么模型档位。

复用停车场的判据（Claude/Codex/Pi 的未完成调用、后台任务、执行者窗口），只补三处差异：
- Agy 没有 park_evidence 支持，这里单独判空闲、取模型档位、认 ACK 文本行；
- OpenCode 缺可信模型与状态证据，一律判不可接管（不猜默认模型）；
- 总管识别按 park_route.HUB_ALIASES 的精确名字，不做模糊匹配。
"""
import json
import os
import time

from tower_app.features.sessions import ai
from tower_app.features.sessions.bgtasks import book as bgbook, table as bgtable
import tower_app.features.sessions.session_children as park_children
import tower_app.features.sessions.session_evidence as park_evidence
import tower_app.features.sessions.session_live as park_route

SUPPORTED = ('claude', 'codex', 'pi', 'agy')
MISSING = ('未记录', '未配置', '')  # 记录里没有就是没有：统一收成空串，绝不补默认值
OPENCODE_WHY = 'OpenCode 缺少可信模型与状态证据，暂不支持一键接管'
TAIL = 8 * 1024 * 1024
AgyBusy = '读不到 Agy 会话记录，判不了是否空闲'
AgyCut = 'Agy 记录太长，只读到尾部且从半行开始：判不了是否空闲'


def agy_path(sid):
    """Agy 会话 id -> transcript_full.jsonl（不存在返回空串）。"""
    sid = str(sid or '').strip()
    if not sid:
        return ''
    try:
        return str(ai.call('agy', 'find', sid) or '')
    except (OSError, ValueError, TypeError):
        return ''


def agy_identity(path, session='', cwd='', runtime='agy'):
    """Agy 的记录里不写会话号，会话号是它自己建的目录名 -> (ok, reason)。
    认的是：记录就在这个会话号的目录里，且 Agy 登记过工作目录时要和窗口的一致。"""
    if not session:
        return False, '拿不到会话 id，无法核对记录身份'
    if not path or os.path.realpath(path) != os.path.realpath(agy_path(session) or os.devnull):
        return False, '这份记录不是这条 Agy 会话的'
    known = ai.call('agy', 'cwd', path)
    if known and cwd and os.path.realpath(known) != os.path.realpath(cwd):
        return False, 'Agy 登记的工作目录和这个窗口的不一致'
    return True, ''


def agy_live(pane_id):
    """这个窗口里此刻是哪条 Agy 会话（Agy 的钩子登记的）；不知道返回空串。"""
    return str(ai.call('agy', 'live_sid', str(pane_id or '')) or '')


def _agy_lines(path, tail=None):
    """Agy 记录尾部 -> (行对象列表, 头部风险)；读不到返回 (None, False)。

    不拿空列表当「没有未完成调用」。头部风险 = 窗口首行只剩半行 JSON（那条记录看不见了），
    或截断后一条完整记录都没读到；这两种情况都不能当「没有悬空调用」判空闲。
    """
    raw = _agy_tail(path, TAIL if tail is None else tail)
    if raw is None:
        return None, False
    cut, lines = raw
    out, torn = [], False
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            got = json.loads(line)
        except ValueError:
            torn = torn or (cut and i == 0)
            continue
        if isinstance(got, dict):
            out.append(got)
    return out, bool(torn or (cut and not out))


def _agy_tail(path, tail):
    """-> (cut, 行 bytes)；cut=True 表示只读到了文件尾部的这一段，头部没读。"""
    try:
        size = os.path.getsize(str(path))
        start = max(0, size - tail)
        with open(str(path), 'rb') as f:
            f.seek(start)
            raw = f.read().split(b'\n')
    except (OSError, TypeError, ValueError):
        return None
    return start > 0, raw


def _agy_calls(lines):
    """Agy 尾部里发起过但没回来的工具调用数（按 step_rows 的配对口径）。

    只对尾部能看见的调用做配对；悬空数 > 0 就拒（宁可拒，不漏判）。
    """
    from tower_app.features.web.core import step_rows as parse
    sent, done = set(), set()
    for row in parse.normalize(list(lines or [])):
        message = row.get('message') if isinstance(row, dict) else None
        content = (message or {}).get('content')
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get('type') == 'tool_use':
                sent.add(str(block.get('id') or ''))
            elif block.get('type') == 'tool_result':
                done.add(str(block.get('tool_use_id') or ''))
    return len({i for i in sent if i} - done)


def _value(raw):
    """记录里的值 -> 可信值或空串；「未记录/未配置」只是停车场的占位说法，不是模型名。"""
    text = str(raw or '').strip()
    return '' if text in MISSING else text


def model_effort(record):
    """记录里的模型与档位 -> {"model","effort"}；缺就是空串（调用方据此拒，绝不补默认值）。"""
    got = check(record)
    return {'model': _value(got.get('model')), 'effort': _value(got.get('effort'))}


def agy_evidence(path):
    """Agy 的证据 -> {verdict, reason, runtime, pending_calls, background, model, effort}。"""
    lines, risky = _agy_lines(path) if path else (None, False)
    base = {'runtime': 'agy', 'pending_calls': None, 'background': None, 'model': '', 'effort': ''}
    if lines is None:
        return {**base, 'verdict': 'refuse', 'reason': AgyBusy}
    pending = _agy_calls(lines)
    if pending is None:
        return {**base, 'verdict': 'refuse', 'reason': AgyBusy}
    meta = ai.call('agy', 'latest', path, default={})
    model = str(meta.get('model') or '')
    effort = str(meta.get('effort') or '')
    if not model:
        return {**base, 'verdict': 'refuse', 'pending_calls': pending, 'background': False,
                'reason': 'Agy 记录里没有模型（未记录），不能在不知道原模型的情况下另起一个会话'}
    got = dict(base, pending_calls=pending, background=False, model=model, effort=effort)
    if pending:
        return {**got, 'verdict': 'refuse', 'reason': f'还有 {pending} 个未结束的内部子任务'}
    if bgbook.running(bgtable.from_rows(lines, 'agy'), time.time())[0]:
        return {**got, 'verdict': 'refuse', 'background': True, 'reason': '还有在跑的后台任务或子会话'}
    if risky:
        # 只读到尾部且首行是半行（或一条完整记录都没读到）：看不见的那段可能有未回结果，判不了空闲
        return {**got, 'verdict': 'refuse', 'reason': AgyCut}
    return {**got, 'verdict': 'ok', 'reason': ''}


def check(record):
    """统一证据入口 -> {verdict, reason, runtime, pending_calls, background, model, effort}。"""
    record = record or {}
    runtime = str(record.get('runtime') or '')
    path = str(record.get('transcript') or '')
    if runtime == 'opencode':
        return {'verdict': 'refuse', 'reason': OPENCODE_WHY, 'runtime': 'opencode',
                'pending_calls': None, 'background': None, 'model': '', 'effort': ''}
    if runtime == 'agy':
        return agy_evidence(path)
    if runtime not in SUPPORTED:
        return {'verdict': 'refuse', 'reason': f'运行时不支持：{runtime or "未记录"}', 'runtime': runtime,
                'pending_calls': None, 'background': None, 'model': '', 'effort': ''}
    verdict = park_evidence.check({'transcript': path, 'runtime': runtime})
    captured = park_evidence.capture(path, runtime) if verdict.get('verdict') == 'ok' else {}
    return {**verdict, 'model': _value(captured.get('model')), 'effort': _value(captured.get('effort'))}


def agy_texts(path):
    """Agy 记录里的助手纯文本块（ACK 核对用）。"""
    from tower_app.features.web.core import step_rows as parse
    lines = _agy_lines(path, tail=4 * 1024 * 1024)[0] or []
    out = []
    for row in parse.normalize(lines):
        if row.get('type') != 'assistant':
            continue
        for block in (row.get('message') or {}).get('content') or []:
            if isinstance(block, dict) and block.get('type') == 'text' and isinstance(block.get('text'), str):
                out.append(block['text'])
    return out


def children(pane):
    """登记在这条会话下的执行者窗口；登记表读不到抛 LookupError（不当成没有）。"""
    return park_children.children(pane)


def children_blocking(pane, fresh=False):
    """有执行者还在干活时的原因；空串=可以接管。"""
    return park_children.blocking(pane, fresh=fresh)


def is_hub(name):
    """会话名是不是某个总管（精确名字，含旧名）。"""
    text = str(name or '').strip()
    if not text:
        return False
    for aliases in park_route.HUB_ALIASES.values():
        for alias in aliases:
            if text == alias or text.startswith(alias + ' ') or text.endswith(' ' + alias):
                return True
    return False


def hub_label(name):
    """总管名 -> 中文标签（工作总管 / 个人总管）；认不出返回空串。"""
    text = str(name or '').strip()
    for key, aliases in park_route.HUB_ALIASES.items():
        for alias in aliases:
            if text == alias or text.startswith(alias + ' ') or text.endswith(' ' + alias):
                return park_route.HUB_NAMES.get(key, alias)
    return ''
