"""停放线的会话记录取证：只读 transcript 尾部，取「最后一个真实回合」和未完成工具调用。"""
import hashlib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from tower_app.features.sessions.bgtasks import book as bgbook, table as bgtable

TAIL = 256 * 1024
SCAN_LIMIT = 64 * 1024 * 1024  # 全文件流式扫描的上限；超过就没有完整生命周期，判不出就返回 None
FP_TAIL = 64 * 1024  # 尾指纹窗口
APPROVAL = re.compile(r'proceed\?|Do you want to|Allow|approve|审批|确认执行', re.I)
_UNFINISHED, _RESULT, _NEW_ASK = '未完成工具调用', '工具结果', '新请求'


def ts_epoch(value):
    """ISO 时间戳 -> 秒；带 Z 或 +08:00 都按同一时刻算，保留毫秒。解析不了返回 None。"""
    text = str(value or '').strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def rows(path, limit=TAIL):
    """记录文件尾部 -> 解析好的行（坏行跳过）；读不到返回 None（跟「空记录」分开）。"""
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - limit))
            raw = f.read().split(b'\n')
    except OSError:
        return None
    out = []
    for row in raw:
        try:
            o = json.loads(row)
        except ValueError:
            continue
        if isinstance(o, dict) and not o.get('isSidechain'):
            out.append(o)
    return out


def local_epoch(text):
    """台账里的本地时刻（%Y-%m-%dT%H:%M）-> 秒；解析不了返回 None。"""
    try:
        return time.mktime(time.strptime(str(text or '').strip(), '%Y-%m-%dT%H:%M'))
    except (TypeError, ValueError):
        return None


def truncated(path, limit=TAIL):
    """记录比读取窗口大 -> True：看不到完整生命周期，证明不了后台任务已结束。"""
    try:
        return os.path.getsize(str(path or '')) > limit
    except OSError:
        return True


def text_of(row):
    content = (row.get('message') or {}).get('content')
    if not isinstance(content, list):
        return str(content or '') if isinstance(content, str) else ''
    return '\n'.join(b.get('text') or '' for b in content if isinstance(b, dict) and b.get('type') == 'text').strip()


def _blocks(row):
    content = (row.get('message') or {}).get('content')
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _after(row):
    """候选回合之后出现的事件算不算「原会话又往下走了」。"""
    kind = row.get('type')
    if kind == 'user':
        return _RESULT if any(b.get('type') == 'tool_result' for b in _blocks(row)) else _NEW_ASK
    if kind == 'assistant':
        return _UNFINISHED if any(b.get('type') == 'tool_use' for b in _blocks(row)) else ''
    return ''


def final_turn(record):
    """-> (最后一轮助手文字, 时间戳, 之后又发生了什么)。只认非侧链记录。

    「还是最后一轮」不靠时长，靠结构：取最后一条助手文字后，再看它之后有没有
    新请求、工具结果或未完成的工具调用；有就不是「停在等你」。
    """
    got = rows(str((record or {}).get('transcript') or ''))
    if not got:
        return '', None, ''
    at = next((i for i in range(len(got) - 1, -1, -1)
               if got[i].get('type') == 'assistant' and text_of(got[i])), None)
    if at is None:
        return '', None, ''
    for row in got[at + 1:]:
        why = _after(row)
        if why:
            return text_of(got[at]), ts_epoch(got[at].get('timestamp')), why
    return text_of(got[at]), ts_epoch(got[at].get('timestamp')), ''


def pending_subtasks(record):
    """记录里发过 tool_use 但还没有对应 tool_result 的个数；读不到记录返回 None（不给 0 冒充已核）。"""
    got = rows(str((record or {}).get('transcript') or ''))
    if got is None:
        return None
    open_calls = set()
    for row in got:
        for b in _blocks(row):
            if b.get('type') == 'tool_use' and b.get('id'):
                open_calls.add(b['id'])
            elif b.get('type') == 'tool_result' and b.get('tool_use_id'):
                open_calls.discard(b['tool_use_id'])
    return len(open_calls)


def block_text(b):
    """一个 content 块的文字：content 可能是串，也可能是 [{type:text,text}]。"""
    c = b.get('content') if isinstance(b, dict) else b
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return '\n'.join(str(x.get('text') or '') for x in c if isinstance(x, dict))
    return ''


def subagents_running(path, park_at):
    """记录同级的 subagents/*.jsonl 里有停放之后仍在写的 -> True；没停放时刻 -> None（不知新旧）。"""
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


def precise_epoch(text):
    """秒级本地时刻（%Y-%m-%dT%H:%M:%S）-> 秒；只在 proof 自己的口径里用，不改 at 的分钟精度。"""
    try:
        return time.mktime(time.strptime(str(text or '').strip(), '%Y-%m-%dT%H:%M:%S'))
    except (TypeError, ValueError):
        return None


def fingerprint(path):
    """整文件流式 sha256 + size/mtime + 尾窗指纹；读不到返回 None（不拿空值冒充「没变」）。"""
    try:
        before = os.stat(str(path))
        h, tail = hashlib.sha256(), b''
        with open(str(path), 'rb') as f:
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                h.update(chunk)
                tail = (tail + chunk)[-FP_TAIL:]
        after = os.stat(str(path))
    except (OSError, TypeError, ValueError):
        return None
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):  # 读的过程中又动了
        return None
    return {'size': after.st_size, 'mtime': after.st_mtime_ns, 'sha256': h.hexdigest(),
            'tail_sha': hashlib.sha256(tail).hexdigest()}


def lifecycle(path, limit=None):
    """全文件流式扫后台/异步任务的派出与完成通知 -> (launched, done) 两个 id 集合。

    读不全、超上限、解码失败都返回 None：看不完整个生命周期就证明不了任务已结束。
    limit 不写死成默认参数：调用时读 SCAN_LIMIT，测试和调参才改得动。
    """
    limit = SCAN_LIMIT if limit is None else limit
    try:
        if os.path.getsize(str(path)) > limit:
            return None
        book, seen, runtime = bgbook.fresh(), set(), 'claude'
        with open(str(path), 'rb') as f:
            for raw in f:
                try:
                    o = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(o, dict) or o.get('isSidechain'):
                    continue
                runtime = bgtable.detect([o]) if runtime == 'claude' else runtime
                bgtable.feed_row(book, o, runtime)
                seen.update(book['open'])
        # 别家的编号会复用、任务会过期：只报此刻确实还开着的
        return seen if runtime == 'claude' else {t.id for t in bgbook.running(book, time.time())[0]}, set(book['ended'])
    except (OSError, TypeError, ValueError):
        return None


def open_tasks(got):
    """记录行 -> 没有结束消息的后台任务；Claude 只认结束消息，别家过了有效期的不算。"""
    runtime = bgtable.detect(got)
    book = bgtable.from_rows(got, runtime)
    return list(book['open'].values()) if runtime == 'claude' else bgbook.running(book, time.time())[0]


def async_running(record, park_at=None):
    """原会话是否还有在跑的后台任务/异步子任务 -> True/False/None。

    None 是证据不足（记录读不到，或比读取窗口大、看不到完整生命周期，或没有停放时刻
    判不了子记录新旧），调用方必须判 A：后台任务一派出就立刻回 tool_result，
    光看「未配对 tool_use」和时长都推不出它是否已结束。
    """
    path = str((record or {}).get('transcript') or '')
    got = rows(path)
    if got is None or truncated(path):
        return None
    if open_tasks(got):
        return True
    return subagents_running(path, park_at)


def last_usage(path, limit=512 * 1024):
    """末次请求的输入量（含缓存）；读不到返回 None。"""
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - limit))
            lines = f.read().split(b'\n')
    except OSError:
        return None
    for raw in reversed(lines):
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        message = o.get('message') if isinstance(o, dict) else None
        u = (message or {}).get('usage') if isinstance(message, dict) else None
        u = u or (o.get('usage') if isinstance(o, dict) else None)
        if isinstance(u, dict):
            total = sum(u.get(k) or 0 for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
            if total:
                return total
    return None


def tail_text(record, lines=6):
    """原会话末尾的助手文字 -> 带出处的字符串；读不到返回 ''。"""
    got = rows(str((record or {}).get('transcript') or ''))
    if not got:
        return ''
    out = []
    for row in reversed(got):
        if row.get('type') != 'assistant':
            continue
        text = ' '.join(text_of(row).split())
        if text:
            out.append('[会话记录] ' + text[:300])
        if len(out) >= lines:
            break
    return '\n'.join(reversed(out))


def transcript_uuid(value):
    """会话值 -> board-status 用的 id：pi 的会话文件路径取文件名里的 uuid，其余原样。"""
    text = str(value or '')
    if text.endswith('.jsonl'):
        text = Path(text).stem.rsplit('_', 1)[-1]
    # 只放行单段安全字符：带 / 或 . 的一律当非法（防路径穿越），不靠长度猜
    return text if re.fullmatch(r'[0-9A-Za-z_-]+', text) else ''
