"""按当前 Codex 分支中的消息身份，核对终端选中的回退点。"""
import json
import time

from tower_plugins.ai_codex import rewind as terminal
from tower_app.features.web.chat import mirror_draft, mirror_img
from tower_app.features.web.core import mirror_locate, mirror_transcript


def history(pane):
    path = mirror_locate.find(pane)
    chain = mirror_locate.chain(path)
    if not chain:
        return []
    lines, _ = mirror_transcript._tail_lines(chain, 16 << 20)
    prompts = []
    for line in lines:
        if not line or b'"response_item"' not in line or b'"user"' not in line:
            continue
        record = json.loads(line)
        entry = mirror_transcript._entry(record)
        if not entry or entry[0] != 'user':
            continue
        texts = mirror_transcript._texts('user', entry[1])
        if len(texts) != 1:
            prompts.append((None, ''))
            continue
        raw = texts[0].strip()
        visible = mirror_transcript._classify('user', raw)
        if not visible:
            continue
        message = None
        if visible[0] == 'me' and entry[2] and not raw.startswith('[外部访客'):
            message = mirror_img.bid('me', visible[2], entry[2])
        prompts.append((message, raw))
    return prompts


def _selection(screen):
    if not terminal.browsing(screen):
        return None
    rows = [terminal._strip(line).strip() for line in screen.splitlines() if '\x1b[7m' in line]
    if not rows or not rows[0].startswith('› ') or any(row.startswith('› ') for row in rows[1:]):
        return None
    return ''.join((''.join(rows)[1:]).split()) or None


def _walk(pid, expected):
    for index, text in enumerate(expected):
        if index and not terminal._keys(pid, 'left'):
            return '终端没有收到定位按键'
        for delay in (0, .05, .15, .35, .85):
            if delay:
                time.sleep(delay)
            selected = _selection(terminal._read_ansi(pid))
            if selected == text:
                break
            if not selected or not index or selected != expected[index - 1]:
                return '终端选中内容与历史不一致，未回退'
        else:
            return '终端选中消息没有移动，未回退'
    return None


def _ready(pane):
    return (pane and pane.get('agent') == 'codex' and pane.get('source') != 'desktop'
            and pane.get('sid') and not pane.get('readonly') and pane.get('status') not in ('在跑', '等确认'))


def restore(pane, message, current):
    if not _ready(pane):
        return 409, '会话已变化或正在运行，请刷新后再试'
    pid = pane['id']
    with mirror_draft.pane_lock(pid):
        try:
            records = history(pane)
            hits = [index for index, row in enumerate(records) if row[0] == message]
            if len(hits) != 1:
                return 409, '当前分支无法唯一找到这条消息，请刷新后再试'
            expected = [''.join(text.split()) for _, text in reversed(records[hits[0]:])]
            if len(expected) > terminal.MAX_STEPS or not all(expected):
                return 409, '消息过远或途经纯图片消息，请在终端回退'
            if any(left == right for left, right in zip(expected, expected[1:])) or (
                    hits[0] and ''.join(records[hits[0] - 1][1].split()) == expected[-1]):
                return 409, '相邻消息的显示内容相同，终端无法区分，请手动回退'
            if terminal.browsing(terminal._read_ansi(pid)):
                return 409, '终端已经打开回退列表，请先退出列表'
            code, body = terminal.open_menu(pane)
            if code != 200:
                return code, body
            return _confirm(pane, message, current, records, expected)
        except (OSError, ValueError):
            return 409, '无法读取当前对话记录，未回退'


def _confirm(pane, message, current, records, expected):
    pid = pane['id']
    sent = False
    try:
        problem = _walk(pid, expected)
        if problem:
            return 409, problem
        fresh = current()
        if not _ready(fresh) or fresh['sid'] != pane['sid'] or history(fresh) != records:
            return 409, '定位期间会话发生变化，未回退'
        if _selection(terminal._read_ansi(pid)) != expected[-1]:
            return 409, '终端选中消息发生变化，未回退'
        sent = terminal._keys(pid, 'enter')
        if not sent or not terminal._wait(pid, terminal.reverted):
            return 409, '未收到回退确认，请核对终端后再操作'
        return 200, json.dumps(dict(done=True, message=message, label='Restore conversation'))
    finally:
        if not sent and _ready(current()):
            terminal.cancel(pane)
