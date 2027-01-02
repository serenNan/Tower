"""发送回执：在会话记录里认出刚发的那条，网页才收掉「已发送」卡片。"""
import json
import math
import os
import re

from tower_app.features.web.chat import mirror_send_proof as proof
from tower_app.features.web.core.step_rows import _clean_user

_ATTACH_LINE = re.compile(r'(?m)^[ \t]*\[附 \d+ 个文件\]')


def _records(transcript, pos):
    """从 pos 往后逐行推进 (位置, USER_INPUT dict | None)；未写完的半行留给下次。"""
    with open(transcript, 'rb') as f:
        f.seek(pos)
        for line in f:
            pos += len(line)
            if not line.endswith(b'\n'):
                return
            d = None
            if b'"USER_INPUT"' in line:
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict) and parsed.get('source') == 'USER_EXPLICIT' and parsed.get('type') == 'USER_INPUT':
                        d = parsed
                except ValueError:
                    pass
            yield pos, d


def _match(body, key_fn, target, empty_key):
    """检查 agy USER_INPUT 正文是否包含目标消息哈希 -> ('exact' | 'merged' | None)。
    agy 忙时会将多条排队输入（用户连发、附件后追加、同伴消息+用户消息）按换行拼成同一条 USER_INPUT。"""
    if not body:
        return None
    if target == empty_key:
        # 仅当整条记录本身就是纯附件（剥附件后无正文）且含独立附件头时才认纯图，避免图文消息误核销未送达纯图
        return 'exact' if key_fn(body) == empty_key and _ATTACH_LINE.search(body) else None
    if key_fn(body) == target:
        return 'exact'
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    for i in range(len(lines)):
        acc = ''
        for j in range(i, min(len(lines), i + 12)):
            acc = lines[j] if not acc else acc + '\n' + lines[j]
            if key_fn(acc) == target:
                return 'merged'
            if len(acc) >= 220:
                break
    return None


def receipt(transcript, row, key_fn, empty_key, taken_keys=()):
    """从 pos 往后翻 agy transcript_full.jsonl：命中发送后新增 USER_INPUT 即记 read。
    taken_keys 为 {(mark_pos, key)}：同条合并记录可同时核销不同正文的多条消息，但不重复核销同文。"""
    pos, target, status, mark = row['pos'], row['key'], row['diagnostic'], row.get('mark')
    until = row['at'] + proof.NEAR if row['proof'].startswith(proof.BLIND) else math.inf
    if pos > os.path.getsize(transcript):
        return dict(pos=None), False
    for pos, d in _records(transcript, pos):
        if not d:
            continue
        ts = proof.epoch(d.get('created_at'))
        if not (int(row['at']) - 1 <= ts <= until):
            continue
        if (pos, target) in taken_keys:
            continue
        body = _clean_user(d.get('content') or '')
        hit = _match(body, key_fn, target, empty_key)
        if hit:
            return dict(pos=pos, mark=pos, diagnostic='read'), hit == 'exact'
    return dict(pos=pos, mark=mark, diagnostic=status), False
