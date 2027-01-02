"""发给会话的话碰上它有确认框在等：先存着，框没了按先后替用户发出去，再念一声。只留到发出去或过期为止。"""
import json
import re
import threading
import time
import uuid
from contextlib import contextmanager

import fcntl

from tower_app.features.sessions import session_wake
from tower_app.features.web.core import fail_log, mirror_preview, safe_save
from . import log, voice_brief as brief, voice_confirm as pending, voice_follow as follow

KEEP_S = 2*3600
EVERY_S = 5
DRAFT_S = 30       # 终端里有没发的字：这么久没动过才当是旧稿
WAKE = 'wake:'      # 收的人还睡着：窗口这一栏写「wake:会话 id」，送之前先叫醒
WAKING_S = 60       # 刚应过声的有人在叫醒，后台先不插手
POLISHING_S = 15    # 刚应过声的有人在润色，同上
UNTOUCHED = '会话在等确认', '终端输入框不可用', '读不到终端输入框', '终端可能剩部分旧稿', '无法核实会话身份'      # 还没动手就退回来的；别的退回都可能已经打了字，不敢再发一遍
SENT = '刚才存着的那句，已经发给{}了'
UNSURE = '刚才给{}存着的那句，不确定有没有发出去，先看一眼再说'
_lock = threading.Lock()
_thread, _off = None, False
_drafts = {}       # 会话窗口 →（框里的字, 几时开始是这样）


def blocked(code, message):
    """会话有确认框在等，所以没收：框没了就能发。"""
    return code == 409 and str(message).startswith('会话在等确认')


def _folder():
    return pending._folder()/'held'


@contextmanager
def _locked(name='.lock'):
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder/name).open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield folder


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return None


def rows():
    """还没送到的，早的在前。"""
    return sorted(filter(None, map(_read, _folder().glob('*.json'))), key=lambda item: item['since'])


def put(identity, title, text, promised=False, note='', polish=False):
    """存下一句；同一会话存过一模一样的不再存。promised：已经跟他说转过去了，顺利送到就不用再念。note 附在后面；polish：送之前再润色。"""
    with _locked() as folder:
        if any(item['identity'][0] == identity[0] and text+note in (item['text'], item.get('raw')) for item in rows()):
            return
        item = dict(id=uuid.uuid4().hex, identity=identity, title=title, text=text+note, since=time.time(), promised=promised)
        if polish:
            item.update(raw=text+note, note=note, polish=True)
        safe_save.write(folder/(item['id']+'.json'), json.dumps(item, ensure_ascii=False), mode=0o600)
    log(('先应声，马上投递 ' if promised else '会话有确认框，先存着 ')+identity[0], 0)


def sending(pane_id):
    """往这个会话发东西的都先拿这把锁，跨进程有效：补发、当场发、取消不会撞在一起，先后也不会乱。"""
    return _locked('.sending-'+re.sub(r'\W', '_', pane_id))


def waiting(identity):
    """这个会话还有没送到的。"""
    return any(_same(item['identity'], identity) for item in rows())


def settling(identity):
    """前面那句只是还在润色，不是对方收不了。"""
    return any(item.get('polish') and _same(item['identity'], identity) for item in rows())


def cancel(pane_id):
    """用户不想发了：这个会话存着的都不要，返回去掉几句。正往外发的那句等它发完，算发了。"""
    with sending(pane_id):
        mine = [item for item in rows() if item['identity'][0] == pane_id]
        for item in mine:
            (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
        return len(mine)


def said():
    """附给前台：哪几句还存着。"""
    return ''.join(f'还存着没送到的一句：给{brief.name(item["title"])}：{brief.gist(item["text"])}，'
                   +('正在叫醒它，醒了' if item['identity'][0].startswith(WAKE) else '它有确认框在等，框没了')+'系统自己会发，别重发。' for item in rows()[:3])


def _same(kept, now):
    """还是当初那个会话：窗口、终端、是谁、哪次对话都没换；只改了名字的算同一个。"""
    return [*kept[:3], kept[4]] == [*now[:3], now[4]]


def _typing(row):
    """用户正在这个会话的终端里打字，发过去会把他的字冲掉。"""
    from tower_app.features.web.chat import mirror_send
    text = mirror_send.draft(row['pane_id'], row['agent'])
    if not text:
        _drafts.pop(row['pane_id'], None)
        return False
    was, since = _drafts.get(row['pane_id'], (None, 0))
    if was != text:
        since = time.time()
        _drafts[row['pane_id']] = text, since
    return time.time()-since < DRAFT_S


def _one(item, sessions, path, hit=None):
    """试着送这一句；返回念给用户的结果，还得接着等的返回 None。真要往外发了才改名，发到一半断掉就不会再发第二遍。"""
    from tower_app.features.web.chat import mirror_send
    from . import voice_dispatch as dispatch
    name = brief.name(item['title'])
    if item['identity'][0].startswith(WAKE):
        if time.time()-item['since'] > KEEP_S:
            return f'刚才给{name}存着的那句，等太久没发，要发就再说一遍'
        if not hit:
            return f'{name}没叫醒，刚才那句没发出去：{brief.gist(item["text"])}'
        with sending(hit[0]['pane_id']):
            return _one(dict(item, identity=dispatch._identity(hit[1])), [hit], path)
    row, pane = next(((row, pane) for row, pane in sessions if row['pane_id'] == item['identity'][0]), (None, None))
    if not row or not _same(item['identity'], dispatch._identity(pane)):
        return f'刚才存着的那句没发出去，{name}已经关了或换过了'
    if time.time()-item['since'] > KEEP_S:
        return f'刚才给{name}存着的那句，等太久没发，要发就再说一遍'
    if pane.get('agent_status') == 'blocked' or mirror_send.prompting(row['pane_id']) or not item.get('promised') and _typing(row):
        return None
    taken = path.rename(path.with_suffix('.taken'))
    code, message = dispatch._send(dict(id=row['pane_id'], agent=row['agent'], status=row['status']), item['text'], pane)
    if code == 409 and str(message).startswith(UNTOUCHED):
        taken.rename(path)
        return None
    log('补发 '+row['pane_id'], code)
    if 200 <= code < 300:
        follow.watch(row['pane_id'], row['title'], dispatch.sid(pane))
        return SENT.format(name)
    if code == 403:
        return f'刚才存着的那句没发出去，{name}收不了'
    if str(message).startswith('自动唤醒失败'):
        return f'{name}没叫醒，刚才那句没发出去：{brief.gist(item["text"])}'
    if session_wake.strayed(message):      # 确定没发，也别自动再发：它没回到原来干活的地方
        return f'刚才存着的那句没发出去，{name}醒来后没回到原来的隔离工作区，先看一眼再说'
    return UNSURE.format(name)


def flush():
    """每个会话试最早的一句；前一句没走，后一句不抢先。"""
    from . import voice_dispatch as dispatch
    first, taken = {}, set()
    for path in sorted(_folder().glob('*.taken')):      # 上回发到一半服务重启了
        item = _read(path)
        if item:
            first[item['identity'][0]] = None
    for item in rows():
        if item['identity'][0].startswith(WAKE) and time.time()-item['since'] < WAKING_S:
            continue
        if item.get('polish') and time.time()-item['since'] < POLISHING_S:
            taken.add(item['identity'][0])      # 它后面的也等着，不抢先
        if item['identity'][0] not in taken:
            first.setdefault(item['identity'][0], item)
    if not first:
        return
    sessions = list(dispatch._sessions(reuse=True))
    for pane_id, item in first.items():
        try:
            _next(pane_id, item, sessions)
        except Exception as error:      # 一个会话出岔子，不耽误后面的
            log('补发出错 '+pane_id+' '+type(error).__name__, 1)


def deliver(pane_id):
    """刚应过声的马上送：这个会话存着的按先后一句句发；有一句走不了就停下，跟他说一声，余下的由后台接着试。"""
    from . import voice_dispatch as dispatch
    try:
        sessions = list(dispatch._sessions(reuse=True))
        for item in [item for item in rows() if item['identity'][0] == pane_id]:
            _next(pane_id, item, sessions)
            if _stuck(pane_id, item):
                return
    except Exception as error:      # noqa: BLE001 后台线程，没人接；话还存着，后台会再试
        log('应过声的没发成 '+pane_id+' '+type(error).__name__, 1)


def _stuck(pane_id, item):
    """这句还没走成：应过声的都不算顺利送到了，一起说一声。锁里改，免得把刚发走、刚取消的又写回来。"""
    with sending(pane_id) as folder:
        if not (folder/(item['id']+'.json')).exists():
            return False
        kept = [one for one in rows() if one['identity'][0] == pane_id and one.get('promised')]
        for one in kept:
            safe_save.write(folder/(one['id']+'.json'), json.dumps(dict(one, promised=False), ensure_ascii=False), mode=0o600)
    if kept:
        follow.tell(f'{brief.name(item["title"])}现在收不了，刚才{"那句" if len(kept) == 1 else f"那{len(kept)}句"}先存着，能收了就替你发')
    return True


def _polish(item, pane_id):
    """应过声的这时才润色，用户不用等；没润成就发原话。润好先记下，没送成也不再润。一个会话一次只润一句，别人润过的不重来。"""
    from . import voice_dispatch as dispatch
    queue = item['identity'][0]
    path = _folder()/(item['id']+'.json')
    with _locked('.polishing-'+re.sub(r'\W', '_', queue)):
        item = _read(path)
        if not item or not item.get('polish'):
            return
        note, raw = item['note'], item['raw']
        text = raw[:len(raw)-len(note)]
        try:
            text = dispatch._polish_for_session(dict(pane_id=pane_id), text, dispatch.VOICE_OPT_TIMEOUT_S)
        except Exception as error:      # noqa: BLE001 润色坏了不能连话都丢了
            log('送前润色出错，发原话 '+pane_id+' '+type(error).__name__, 1)
        with sending(queue):      # 只换正文：这工夫里可能已经取消、送走，或记成没送顺
            if now := _read(path):
                safe_save.write(path, json.dumps(dict(now, text=text+note, polish=False), ensure_ascii=False), mode=0o600)


def _next(pane_id, item, sessions):
    from . import voice_dispatch as dispatch
    waking = item and pane_id.startswith(WAKE) and time.time()-item['since'] <= KEEP_S
    hit = dispatch.wake_helper(item['identity'][4], item['title']) if waking else None      # 叫醒要好几秒，不占着锁，这时说不发了来得及
    if item and item.get('polish') and time.time()-item['since'] <= KEEP_S and (hit or not pane_id.startswith(WAKE)):
        _polish(item, hit[0]['pane_id'] if hit else pane_id)      # 也不占着锁
    with sending(pane_id) as folder:
        for path in folder.glob('*.taken'):         # 拿到锁还在的就是上回剩下的：不重发，免得办两遍
            left = _read(path)
            if left and left['identity'][0] == pane_id:
                follow.tell(UNSURE.format(brief.name(left['title'])))
                path.unlink(missing_ok=True)
        path = item and folder/(item['id']+'.json')
        item = path and _read(path)
        if not item:           # 等锁的工夫用户说不发了
            return
        told = _one(item, sessions, path, hit)
        if told:
            if not (item.get('promised') and told == SENT.format(brief.name(item['title']))):
                follow.tell(told, follow.SAY_S if told == SENT.format(brief.name(item['title'])) else follow.KEEP_S)
            path.unlink(missing_ok=True)
            path.with_suffix('.taken').unlink(missing_ok=True)


def ensure():
    """服务里只留一个；预览副本不替用户发。"""
    global _thread, _off
    with _lock:
        _off = False
        if _thread or not mirror_preview.starts_background_workers():
            return
        _thread = threading.Thread(target=_run, daemon=True, name='voice-held')
        _thread.start()


def stop():
    global _off
    _off = True


def _run():
    global _thread
    while True:
        with _lock:
            if _off:
                _thread = None
                return
        try:
            flush()
        except Exception:  # noqa: BLE001 后台线程，没人接；下一轮再试
            fail_log.note()
        time.sleep(EVERY_S)
