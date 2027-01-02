"""恢复回执 marker：新会话「真读过文档」的凭据，只认目标新会话自己写的整行。

marker 在**恢复代次确定之后**才生成（ready 时还没有代次，也不能往已定稿正文里追加末行：
正文哈希是上级定的，改一个字就核不上）。所以 marker = 代次 + 正文哈希 + nonce，落在作业
文件的 resume 里，通过 prompt 让新会话原样单独回一行，收尾前到**新会话自己的 transcript**
里按「非 sidechain 的 assistant 正文、精确整行」核。

用户消息、tool_result、源会话、旧代次的 marker、只是引用示例（行里还夹了别的字）都不算：
身份存在不等于读过文档。
"""
import hashlib
import json
import os
import re
import time

PREFIX = 'PARK-ACK'
TAIL = 4 * 1024 * 1024  # 只看新会话尾部：恢复刚发生，marker 一定在末尾
POLL = 1.0
TIMEOUT = 300.0


def body_sha(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def make(generation, sha, nonce=''):
    """-> 这一代恢复唯一的一行 marker。"""
    gen = str(generation or '').strip()
    if not gen:
        raise ValueError('没有恢复代次就不能生成恢复 marker')
    return f'{PREFIX} {gen}:{str(sha or "")[:12]}:{str(nonce or "")}'


def marker_of(record):
    """作业文件里的 resume 段 -> marker；没绑代次时返回 ''（那时还不该有 marker）。"""
    resume = (record or {}).get('resume') if isinstance(record, dict) else None
    resume = resume if isinstance(resume, dict) else {}
    gen = str(resume.get('generation') or '')
    if not gen:
        return ''
    sha = str(resume.get('body_sha256') or '')
    nonce = str(resume.get('nonce') or '')
    if not sha:
        return ''
    return make(gen, sha, nonce)


def _rows(path):
    try:
        size = os.path.getsize(str(path))
        with open(str(path), 'rb') as f:
            f.seek(max(0, size - TAIL))
            raw = f.read().split(b'\n')
    except (OSError, TypeError, ValueError):
        return []
    out = []
    for line in raw:
        try:
            got = json.loads(line)
        except ValueError:
            continue
        if isinstance(got, dict):
            out.append(got)
    return out


def _texts(row):
    """一行记录里属于「助手正文」的纯文本块；tool_result / 用户消息天然不在里面。"""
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
    # codex 老形状：payload.type == 'message'
    payload = row.get('payload') if isinstance(row.get('payload'), dict) else {}
    if payload.get('role') == 'assistant':
        for b in payload.get('content') or []:
            if isinstance(b, dict) and isinstance(b.get('text'), str):
                out.append(b['text'])
    return out


def _is_assistant(row):
    if row.get('isSidechain'):
        return False
    if row.get('type') == 'assistant':
        return True
    msg = row.get('message') if isinstance(row.get('message'), dict) else {}
    if msg.get('role') == 'assistant':
        return not row.get('isSidechain')
    payload = row.get('payload') if isinstance(row.get('payload'), dict) else {}
    return payload.get('role') == 'assistant' and not row.get('isSidechain')


def found(path, marker):
    """目标会话的正文里是否有**单独一行、与 marker 完全相同**的回复。"""
    marker = str(marker or '').strip()
    if not marker or not path:
        return False
    for row in _rows(path):
        if not _is_assistant(row):
            continue
        for text in _texts(row):
            if any(line.strip() == marker for line in str(text).splitlines()):
                return True
    return False


def wait_ack_timeout():
    """本次等 ACK 的上限（秒）：$PARK_ACK_TIMEOUT 可调，默认 300。"""
    try:
        return float(os.environ.get('PARK_ACK_TIMEOUT') or TIMEOUT)
    except (TypeError, ValueError):
        return TIMEOUT


def wait_ack(path, marker, timeout=None, interval=None):
    """有界轮询 -> True/False；超时返回 False（资源保留、可重试，绝不无界阻塞调用方）。"""
    limit = wait_ack_timeout() if timeout is None else float(timeout)
    step = float(interval if interval is not None else POLL)
    deadline = time.monotonic() + max(0.0, limit)
    while True:
        if found(path, marker):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(step, max(0.0, deadline - time.monotonic())))


def prompt_line(marker):
    """给新会话的唯一回复要求：独立一行、原样回、别夹别的字。"""
    return (f'读完请把下面这一行**独立一行、原样**回给我（前后不加别的字、不要放进引用或代码块）：\n'
            f'{marker}')


def _session_paths(session):
    """按会话 id 找 jsonl（claude / codex / pi 三种命名）；找不到返回 []。"""
    import glob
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
