"""只读写工具记录，提取会话及其子代理/Codex 写过的 handoff 文档。"""
import ast
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

_CACHE, _PENDING, _WORKER, _PANES, _INDEX = {}, {}, [], [0, {}], {}
_LOCK, _INDEX_LOCK = threading.Lock(), threading.Lock()
WRITE_TOOLS = {'Write', 'Edit', 'MultiEdit', 'NotebookEdit'}
PATCH_PATH = re.compile(r'^\*\*\* (?:Add File|Update File|Move to): (.+)$', re.M)


def remember(groups):
    _PANES[:] = [time.monotonic(), {p['id']: p for _, ps in groups for p in ps}]


def pane_for(pid, refresh=True):
    """直接 for_task 的兜底；列表/详情已有 pane 时无须再调用 herdr。"""
    if not pid:
        return None
    if refresh and time.monotonic() - _PANES[0] >= 3:
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        remember(mirror_sessions.sessions() or [])
    return _PANES[1].get(pid)


def _path(value, cwd):
    if not isinstance(value, str) or not value or '\0' in value:
        return None
    if not os.path.isabs(value) and not cwd:
        return None
    path = os.path.abspath(os.path.join(cwd or '', value))
    return path if '/.local/handoff/' in path and Path(path).suffix.lower() in ('.html', '.md') else None


_LITERAL = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`'


def _literal(text):
    if text.startswith('`'):
        return '' if '${' in text else re.sub(r"\\([nrt`\\])", lambda m: {'n': '\n', 'r': '\r', 't': '\t'}.get(m[1], m[1]), text[1:-1])
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return ''


def _code_only(code):
    """保留偏移，屏蔽 JS 注释和字符串；字符串参数仍从原文读取。"""
    ignored = r'//[^\r\n]*|/\*.*?(?:\*/|$)|' + _LITERAL
    return re.sub(ignored, lambda m: re.sub(r'[^\r\n]', ' ', m[0]), code, flags=re.S)


def _exec_patches(code):
    patches, executable = [], _code_only(code)
    for call in re.finditer(r'\btools\.apply_patch\(\s*', executable):
        # 屏蔽后的参数也是空格，因此只用左括号之前的稳定偏移。
        start = executable.index('(', call.start()) + 1
        rest = code[start:].lstrip()
        literal = re.match(_LITERAL, rest)
        if literal:
            patches.append(_literal(literal[0]))
        else:
            variable = re.match(r'([A-Za-z_$][\w$]*)\s*\)', rest)
            if variable:
                pattern = r'\b(?:const|let|var)\s+' + re.escape(variable[1]) + r'\s*='
                assignments = list(re.finditer(pattern, executable[:call.start()]))
                if assignments:
                    literal = re.match(r'\s*(' + _LITERAL + r')\s*;', code[assignments[-1].end():])
                    if literal:
                        patches.append(_literal(literal[1]))
    return '\n'.join(p for p in patches if isinstance(p, str))


def _patches(payload):
    """Codex 原生 custom_tool_call 和旧版 function_call。"""
    name = payload.get('name', '').rsplit('.', 1)[-1]
    if name == 'exec' and isinstance(payload.get('input'), str):
        return _exec_patches(payload['input'])
    if name != 'apply_patch':
        return ''
    value = payload.get('input', payload.get('arguments', ''))
    if isinstance(value, dict):
        return value.get('patch', '')
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed.get('patch', '') if isinstance(parsed, dict) else parsed if isinstance(parsed, str) else ''
        except ValueError:
            return value
    return ''


_HEAD, _BIG = 64, 128 << 10  # 待读超过 _BIG 字节交后台线程


def _row(line, cwd):
    """解析一行，返回 (新 cwd, 本行写过的路径集合)。"""
    found = set()
    try:
        row = json.loads(line)
    except (ValueError, UnicodeError):
        return cwd, found
    if not isinstance(row, dict):
        return cwd, found
    payload = row.get('payload') or {}
    if row.get('type') in ('session_meta', 'turn_context') and isinstance(payload, dict):
        cwd = payload.get('cwd') or cwd
    cwd = row.get('cwd') or cwd
    content = (row.get('message') or {}).get('content')
    for tool in content if isinstance(content, list) else []:
        if not isinstance(tool, dict) or tool.get('type') != 'tool_use' or tool.get('name') not in WRITE_TOOLS:
            continue
        args = tool.get('input') or {}
        if isinstance(args, dict) and (p := _path(args.get('file_path') or args.get('notebook_path'), cwd)):
            found.add(p)
    if row.get('type') == 'response_item' and isinstance(payload, dict):
        for value in PATCH_PATH.findall(_patches(payload)):
            if p := _path(value, cwd):
                found.add(p)
    return cwd, found


def _read(path, entry=None, polite=False):
    """从 entry 记下的偏移续读；返回新 entry。开头 64 字节对不上就从头来。"""
    off, cwd, found = (entry['off'], entry['cwd'], set(entry['found'])) if entry else (0, '', set())
    head, tail = b'', set()
    try:
        with open(path, 'rb') as src:
            if off:
                src.seek(max(0, off - _HEAD))
                if src.read(min(off, _HEAD)) != entry['head']:
                    off, cwd, found = 0, '', set()
            src.seek(off)
            for n, line in enumerate(src):
                if polite and n % 512 == 511:
                    time.sleep(0.002)  # 后台整份解析让出 GIL，不拖慢请求线程
                # 先用子串预筛：聊天、工具输出、图片行不解码不解析。
                hit = b'apply_patch' in line or b'"session_meta"' in line or b'"turn_context"' in line or (
                    b'"tool_use"' in line and (b'"Write"' in line or b'"Edit"' in line or b'"MultiEdit"' in line or b'"NotebookEdit"' in line))
                if not line.endswith(b'\n'):  # 写到一半的最后一行：能解析就暂计入，偏移不前进
                    tail = _row(line, cwd)[1] if hit else tail
                    break
                if hit:
                    cwd, got = _row(line, cwd)
                    found |= got
                off += len(line)
            src.seek(max(0, off - _HEAD))
            head = src.read(min(off, _HEAD))
    except OSError:
        pass
    return dict(off=off, cwd=cwd, found=found, head=head, result=found | tail)


def _store(path, entry):
    if len(_CACHE) >= 512:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[str(path)] = entry


def _scan_batch(jobs):
    """子进程里批量解析（不占主进程 GIL）；返回 {path: entry}，失败返回 None。"""
    wire = [dict(path=p, entry=base and dict(off=base['off'], cwd=base['cwd'], found=sorted(base['found']), head=base['head'].hex()))
            for p, (base, _) in jobs.items()]
    try:
        run = subprocess.run([sys.executable, '-I', __file__], input=json.dumps(wire), capture_output=True,
                             text=True, timeout=300, preexec_fn=lambda: os.nice(10))
        out = {}
        for line in run.stdout.splitlines():
            row = json.loads(line)
            out[row['path']] = dict(row, found=set(row['found']), result=set(row['result']), head=bytes.fromhex(row['head']))
        return out if run.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _worker():
    """单个后台线程取走全部待读，交子进程解析；子进程不可用时退回本进程礼让式读取。"""
    while True:
        with _LOCK:
            if not _PENDING:
                _WORKER.clear()
                return
            jobs = dict(_PENDING)
        done = _scan_batch(jobs) or {}
        for path, (base, key) in jobs.items():
            entry = done.get(path) or _read(path, base, polite=True)
            entry['key'] = key
            with _LOCK:
                _store(path, entry)
                _PENDING.pop(path, None)


def _main():
    for job in json.loads(sys.stdin.read()):
        base = job['entry'] and dict(job['entry'], found=set(job['entry']['found']), head=bytes.fromhex(job['entry']['head']))
        entry = _read(job['path'], base)
        print(json.dumps(dict(entry, path=job['path'], found=sorted(entry['found']), result=sorted(entry['result']), head=entry['head'].hex())), flush=True)


def wait_background(timeout=30):
    """测试用：等后台解析队列清空。"""
    deadline = time.monotonic() + timeout
    while _PENDING and time.monotonic() < deadline:
        time.sleep(0.01)
    while _WORKER and time.monotonic() < deadline:
        time.sleep(0.01)


def _cached(path):
    try:
        stat = os.stat(path)
    except OSError:
        return set()
    key = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
    with _LOCK:
        hit = _CACHE.get(str(path))
        if hit and hit['key'] == key:
            return hit['result']
        # 只追加才续读；变小、换 inode、同大小改写都整份重读。
        base = hit if hit and hit['key'][0] == key[0] and key[1] > hit['key'][1] else None
        if key[1] - (base['off'] if base else 0) >= _BIG:
            # 大段待读不在请求线程里做：先沿用旧结果（冷启动为空），后台读完并入。
            _PENDING.setdefault(str(path), (base, key))
            if not _WORKER:
                _WORKER.append(threading.Thread(target=_worker, daemon=True))
                _WORKER[0].start()
            return hit['result'] if hit else set()
        entry = _read(path, base)
        entry['key'] = key
        _store(path, entry)
        return entry['result']


def _transcript(session):
    """transcript_path 对每个 sid 都 glob 一遍项目目录，没有 transcript 的 pane 每次落空；
    这里每个根目录列一次建 sid 索引，缺 sid 时最多每 10 秒重列一次。"""
    sid = re.sub(r'[^0-9A-Za-z-]', '', session.get('sid') or '')
    if not sid:
        return None
    codex = session.get('agent') == 'codex'
    if codex:
        base, pattern = os.environ.get('TOWER_CODEX_SESSIONS') or os.path.expanduser('~/.codex/sessions'), None
    else:
        base, pattern = os.environ.get('TOWER_CLAUDE_PROJECTS') or os.path.expanduser('~/.claude/projects'), '*/*.jsonl'
    index = _INDEX.setdefault((base, codex), [-99, []])
    tail = f'-{sid}.jsonl' if codex else f'/{sid}.jsonl'
    for _ in range(2):
        for f in index[1]:
            if f.endswith(tail):
                return f if os.path.exists(f) else None
        seen = index[0]
        if time.monotonic() - seen < 10:
            return None
        with _INDEX_LOCK:  # 并发只列一次：上万个文件，各列各的会互相拖成几秒
            if index[0] == seen:
                if codex:
                    from tower_app.features.sessions import ai
                    names = ai.call('codex', 'candidates', base, default=[])
                else:
                    names = glob.glob(f'{base}/{pattern}')
                index[:] = [time.monotonic(), names]
    return None


def paths(pane):
    if not pane:
        return set()
    found = set()
    for session in [pane, *pane.get('codex', [])]:
        path = _transcript(session)
        if not path:
            continue
        found.update(_cached(path))
        if session.get('agent') != 'codex':
            folder = Path(path).with_suffix('') / 'subagents'
            for child in folder.glob('agent-*.jsonl'):
                found.update(_cached(child))
    return found


if __name__ == '__main__':
    _main()
