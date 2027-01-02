"""mirror_send_proof.py — 发出去的消息有没有真进会话，以会话记录为准；回执落盘，看板重启不丢。

页面只带最近 30 条：发完就切走、会话又写了一大段，或看板重启过，都会找不到那条气泡，
卡片就一直停在「结果未确认」要人手动清。这里从发出那一刻的位置往后翻记录找证据。
落盘只有哈希、时刻和状态，没有原文。
"""
import json
import math
import mmap
import os
from datetime import datetime
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core import safe_save
from tower_app.features.web.core import fail_log, mirror_preview

NEAR = 60  # 秒：只有图片的消息看不出是哪张，发出后这么久以内进会话或进队列的才认
AFTER = 20  # 秒：先让页面自己对上气泡，免得卡片先收掉、真消息晚一拍才出现
READ_REASONS = ('absorbed_mid_turn', 'delivered_to_agent')
MINE, BLIND = '*', '?'  # 队伍里这条自己的记号；键以 ? 开头＝纯图片，记录里看不出是哪张，只凭排队先后和时间认
FIELDS = dict(id=str, pane=str, identity=str, key=str, payload_hash=str, cursor=(str, type(None)), before=(list, type(None)), at=(int, float),
              state=str, ambiguous=bool, checked=bool, diagnostic=str, proof=str, pos=(int, type(None)), line=list, skip=int)



def path():
    return Path(os.environ.get('TOWER_SEND_RECEIPTS') or docs.main_repo() / '.local' / 'send-receipts.json')


def _whole(r):
    return (isinstance(r, dict) and all(isinstance(r.get(k, ...), kind) for k, kind in FIELDS.items())
            and isinstance(r.get('match', ''), str) and isinstance(r.get('claimed', []), list)
            and isinstance(r.get('mark'), (int, type(None)))
            and all(isinstance(x, str) for k in ('before', 'line', 'claimed') for x in r.get(k) or ()))


def load():
    """-> [回执]；没有、读坏了都当空，字段不全的那条丢掉，绝不拦发送。投到一半时重启的只能算未知。"""
    try:
        rows = json.loads(path().read_text(encoding='utf-8'))
        good = [r for r in rows if _whole(r)]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        fail_log.note()
        return []
    return [dict(r, state='unknown' if r['state'] == 'requesting' else r['state']) for r in good]


def save(rows):
    if mirror_preview.active():  # 预览副本不碰线上那份
        return
    try:
        safe_save.write(path(), json.dumps(list(rows)).encode())
    except OSError:
        fail_log.note()


def epoch(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return 0


def _text(d):
    content = (d.get('message') or {}).get('content')
    if isinstance(content, list):
        content = '\n'.join(x.get('text') or '' for x in content if isinstance(x, dict) and x.get('type') == 'text')
    return content if isinstance(content, str) else ''


def _records(transcript, pos, end=None):
    """从 pos 往后逐条给出 (这条之后的位置, 用户消息或排队记录)，别的记录给空的；写到一半的行不给，留给下次。"""
    with open(transcript, 'rb') as f:
        f.seek(pos)
        for line in f:
            pos += len(line)
            if not line.endswith(b'\n') or end is not None and pos > end:
                return
            d = None
            if b'"user"' in line or b'"queue-operation"' in line:
                try:
                    d = json.loads(line)
                except ValueError:
                    pass
            yield pos, d if isinstance(d, dict) else {}


def _said(d, key, proof):
    """这条是不是会话收到了用户说的那句话。"""
    return d.get('type') == 'user' and not d.get('isMeta') and not d.get('isSidechain') and key(_text(d)) == proof


def _leave(line, d, same):
    """一条排队记录让谁离开了队伍：忙完按序出队（dequeue）、中途读走或会话停了（remove）、按 ↑ 全取回输入框（popAll）。"""
    op = d.get('operation')
    if op == 'popAll':
        line.clear()
    elif op == 'dequeue' and line:
        return line.pop(0)
    elif op == 'remove':
        at = next((i for i, x in enumerate(line) if x in same), None)
        return None if at is None else line.pop(at)


def waiting(transcript, end, key, proof):
    """发送前的队伍 -> ([排队的键]，先进先出, 刚出队、用户消息还没写进来的同文有几条)。
    翻整份记录：排队的话可能早被几兆截图挤到很前面。"""
    line, gone, left = [], None, 0
    with open(transcript, 'rb') as f, mmap.mmap(f.fileno(), end, access=mmap.ACCESS_READ) as m:
        at = 0
        while (at := m.find(b'"queue-operation"', at)) >= 0:
            start, stop = m.rfind(b'\n', 0, at) + 1, m.find(b'\n', at)
            at = stop if stop >= 0 else end
            try:
                d = json.loads(m[start:at])
            except ValueError:
                continue
            if d.get('type') != 'queue-operation':
                continue
            k = key(d.get('content') or '')
            if d.get('operation') == 'enqueue':
                line.append(k)
            else:
                out = _leave(line, d, (k,))
                gone, left = (out, at) if d.get('operation') == 'dequeue' else (gone, left)
    return line, int(gone == proof and not any(_said(d, key, proof) for _, d in _records(transcript, left + 1, end)))


def follow(transcript, row, key, taken=()):
    """从上次翻到的位置接着翻，看这条消息怎么样了 -> (要更新的字段, 是不是直接看到了那条用户消息)。

    diagnostic：queued 在排队；read 会话读到了；unknown 排过队但被取回、或会话停了没读。
    只认发出之后的记录。发送前就在排队的同文先被读走，那只证明它自己。
    mark 是给这条作证的那条记录的位置；taken 是别的消息已经占用的位置：一条记录只能证明一条消息。
    """
    pos, line, skip, proof, status, mark = row['pos'], list(row['line']), row['skip'], row['proof'], row['diagnostic'], row.get('mark')
    until = row['at'] + NEAR if proof.startswith(BLIND) else math.inf
    if pos > os.path.getsize(transcript):
        return dict(pos=None), False  # 记录变短，已经不是那份：位置作废，以后不再作证
    for pos, d in _records(transcript, pos):
        fresh = row['at'] <= epoch(d.get('timestamp')) <= until
        if d.get('type') == 'queue-operation':
            k = key(d.get('content') or '')
            if d.get('operation') == 'enqueue':
                mine = k == proof and fresh and MINE not in line and pos not in taken
                line.append(MINE if mine else k)
                status, mark = ('queued', pos) if mine else (status, mark)
                continue
            queued = MINE in line
            gone = _leave(line, d, (k, MINE) if k == proof else (k,))
            if gone == MINE and (d['operation'] == 'dequeue' or d.get('reason') in READ_REASONS):
                return dict(pos=pos, line=line, skip=skip, mark=mark, diagnostic='read'), False
            if queued and MINE not in line:
                status = 'unknown'
            if gone == proof and d['operation'] == 'dequeue':
                skip += 1  # 紧接着的那条用户消息是它的
        elif _said(d, key, proof):
            if skip:
                skip -= 1
            elif fresh and pos not in taken:
                return dict(pos=pos, line=line, skip=skip, mark=pos, diagnostic='read'), True
    return dict(pos=pos, line=line, skip=skip, mark=mark, diagnostic=status), False
