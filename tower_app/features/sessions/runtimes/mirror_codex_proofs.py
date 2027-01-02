"""按路径增量读取 Claude 派活证据；追加不重新扫描旧 transcript。"""
import copy
import json
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

KINDS = ('claude', 'codex', 'opencode')
LIMIT = 64
_CACHE, _LOCK = OrderedDict(), threading.Lock()


@dataclass
class Scan:
    identity: tuple
    tail: int
    offset: int = 0
    mtime: int = 0
    pending: bytes = b''
    anchor: bytes = b''
    calls: dict = field(default_factory=dict)
    proofs: list = field(default_factory=list)
    result: list = field(default_factory=list)


def _consume(state, line, names):
    if b'agent_started' not in line and not (b'herdr' in line and b'start' in line):
        return
    try:
        obj = json.loads(line)
    except (ValueError, UnicodeError):
        return
    if not isinstance(obj, dict) or obj.get('isSidechain'):
        return
    message = obj.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if obj.get('type') == 'assistant' and block.get('type') == 'tool_use' and block.get('name') == 'Bash':
            command = block.get('input') or {}
            state.calls[block.get('id')] = names(command.get('command')) if isinstance(command, dict) else set()
        if (obj.get('type') == 'user' and block.get('type') == 'tool_result'
                and not block.get('is_error') and state.calls.get(block.get('tool_use_id'))):
            _result(state, block)


def started(text, names, depth=0):
    """命令输出里 agent_started 响应的 agent 字典；名字必须属于该命令真实启动的名字。codex 的输出会再包一层 JSON。"""
    for raw in text.splitlines() if isinstance(text, str) else []:
        try:
            response = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(response, dict) or response.get('error'):
            continue
        if depth < 2 and isinstance(response.get('output'), str) and 'result' not in response:
            yield from started(response['output'], names, depth + 1)
        result = response.get('result') or {}
        agent = result.get('agent') if isinstance(result, dict) else None
        if (isinstance(agent, dict) and result.get('type') == 'agent_started'
                and agent.get('agent') in KINDS and agent.get('name') in names):
            yield agent


def _result(state, block):
    text = block.get('content')
    if isinstance(text, list):
        text = '\n'.join(x.get('text', '') for x in text if isinstance(x, dict) and x.get('type') == 'text')
    state.proofs.extend(started(text, state.calls[block['tool_use_id']]))


def _refresh(path, state, names, tail, consume):
    with open(path, 'rb') as stream:
        stat = os.fstat(stream.fileno())
        identity = (stat.st_dev, stat.st_ino)
        reset = (state is None or state.identity != identity or state.tail != tail
                 or stat.st_size < state.offset or (stat.st_size == state.offset and stat.st_mtime_ns != state.mtime))
        if not reset and state.anchor:
            stream.seek(state.offset - len(state.anchor))
            reset = stream.read(len(state.anchor)) != state.anchor
        if reset:
            state = Scan(identity, tail)
            start = max(0, stat.st_size - tail)
        else:
            start = state.offset
        stream.seek(start)
        added = stream.read(stat.st_size - start)
        state.offset, state.mtime = start + len(added), stat.st_mtime_ns
        state.anchor = (state.anchor + added)[-128:]
        data = added.partition(b'\n')[2] if reset and start else state.pending + added
    lines = data.split(b'\n')
    for line in lines[:-1]:
        consume(state, line, names)
    state.pending = lines[-1]
    preview = copy.copy(state)
    preview.calls, preview.proofs = state.calls.copy(), state.proofs.copy()
    if state.pending:
        consume(preview, state.pending, names)  # 兼容末行无换行；未提交前不重复累积。
    state.result = preview.proofs
    return state


def read(path, names, tail, consume=_consume):
    path = os.fspath(path)
    with _LOCK:
        try:
            stat = os.stat(path)
            state = _CACHE.get(path)
            unchanged = (state is not None and state.identity == (stat.st_dev, stat.st_ino)
                         and state.tail == tail and state.offset == stat.st_size and state.mtime == stat.st_mtime_ns)
            if not unchanged:
                state = _refresh(path, state, names, tail, consume)
            _CACHE[path] = state
            _CACHE.move_to_end(path)
            while len(_CACHE) > LIMIT:
                _CACHE.popitem(last=False)
            return copy.deepcopy(state.result)
        except OSError:
            _CACHE.pop(path, None)
            return []
