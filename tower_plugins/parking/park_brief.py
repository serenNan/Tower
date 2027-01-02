"""短交接：生成 ≤8KB 取证稿、落盘、以及「新会话真读到了」的取证。"""
import os
import time
import uuid
from pathlib import Path

import board_status
import tower_plugins.parking.park_record as rec

ACK_WAIT, ACK_STEP = 20.0, 0.5  # 等新会话复述交接标记的上限；只读记录，不装 hook、不发消息


def new_marker(tid, title):
    """本次运行的唯一标记：首行标题带随机后缀，旧交接的同标题回复不算这次确认。"""
    return f'#{tid} {" ".join(str(title or "").split())} · 短交接 {uuid.uuid4().hex[:6]}'


def build(task, record, snap, tail_text, now, limit=8192, marker=None):
    """短交接：只写能取证的，逐条带出处；取不到出处的写明未取证。"""
    p, e = task.get('parked') or {}, lambda v: ' '.join(str(v or '').split())
    head = marker or new_marker(task.get('id'), task.get('title'))
    rows = []
    add = lambda src, text: rows.append(f'- [{src}] {e(text)}')
    add('台账', f'停放在 {e(p.get("at"))}')
    add('台账', f'在等{e(p.get("waiting_on"))}：{e(p.get("waiting_for"))}')
    if p.get('next_step'):
        add('台账', f'下一步：{e(p["next_step"])}')
    items = _items(rec.final_turn(record)[0]) or \
        [x for x in ((record or {}).get('awaiting_items') or []) if str(x).strip()]
    for x in items[:6]:
        add('会话记录:AWAITING', x)
    if items:
        add('会话记录', '以上是历史记录里的待办原话，不能当成本轮已批准的合/部授权')
    if snap:
        add('git', f'HEAD {snap.get("head")} · 未提交 {snap.get("dirty")} · 未合 {snap.get("unmerged")}')
    if tail_text:
        rows.append(tail_text)
    rows.append('- [原会话] pane ' + e(p.get('old_pane')) + ' · session ' + e(p.get('session')) +
                ' · transcript ' + e((record or {}).get('transcript') or '未取证'))
    rows.append('- [未取证] 原会话的图片、大段工具输出、未落盘推理不在交接里，需要回查原 transcript')
    body, room = '\n'.join(rows), limit - len(head.encode('utf-8')) - 120
    if len(body.encode('utf-8')) > room:  # 超了就截断，并写明去向
        body = body.encode('utf-8')[:room].decode('utf-8', 'ignore') + \
            '\n- [截断] 已到 8KB 上限，其余回查原 transcript'
    return head + '\n' + body + '\n'


def _items(text):
    try:
        return [x for x in (board_status.parse_awaiting(text) or []) if str(x).strip()]
    except (AttributeError, TypeError):
        return []


def handover_dir():
    return Path(os.environ.get('TOWER_HANDOVER_DIR') or (Path(__file__).resolve().parents[2] / '.local/handoff'))


def write(task, text):
    """交接落到 .local/handoff；返回路径。"""
    d = handover_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / f'park-{task.get("id")}.md'
    path.write_text(text, encoding='utf-8')
    return path


def acked(marker, transcript):
    """新会话是否真读到交接：只认「非侧链的助手文字」里出现精确标记；工具结果和用户输入不算。"""
    marker = str(marker or '').strip()
    if not marker:
        return False
    for row in rec.rows(transcript) or []:
        if row.get('type') != 'assistant':
            continue
        if marker in rec.text_of(row):
            return True
    return False


def wait_acked(marker, transcript):
    """等记录里出现交接标记；超时算没读到（fail closed）。"""
    deadline = time.monotonic() + ACK_WAIT
    while True:
        if acked(marker, transcript):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(ACK_STEP)


def last_tokens(record):
    """末次请求的输入量（含缓存）-> int|None。"""
    return rec.last_usage(str((record or {}).get('transcript') or ''))
