"""网页语音的一问一答怎么记进对话记录：每句只记一次，没人来取的回答也补记。"""
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from tower_plugins.voice.talk import voice_asr as asr
from tower_plugins.voice.talk import voice_diary as diary
from tower_plugins.voice.talk import voice_direct as direct
from tower_plugins.voice.talk import voice_dispatch as dispatch
from tower_plugins.voice.talk import voice_polish as polish

LEFT_S = 10      # 页面这么久没来取回答，就当它走了，由别处的刷新代记
GIVE_UP_S = 180  # 再没答就不等了
_open = []       # 交给前台、还没记下回答的：什么时候问的、上次有人来取是几时、怎么取
_views = {}      # 页面 → 他正看着的（会话, 页面）
_answered = []   # 最近记下的回答
_answered_pending = []   # 最近记下的待确认编号，防同一待确认项被不同 turn 重复写两遍
_stale = set()   # 只留了底、没显示的回答；页面后来又念了它，要补记
_asides = []     # 连着几句都不是对它说的：什么时候、哪一句
_rested = None   # 上次是到哪一句歇下的
ASIDES, ASIDE_S = 3, 180      # 这么久以内连着这么多句，就先歇着，等他叫
_record_lock = threading.Lock()
_pool = ThreadPoolExecutor(4, 'voice-polish')
_told = {}       # 正要念的结果：编号 → 文字，念过的留空


def saw(page, at, on):
    """刚开口时页面报的：他正看着哪。"""
    if page:
        _views[page] = at, on
        while len(_views) > 20:
            del _views[next(iter(_views))]


def settle(raw, via, sharp=False, page=None):
    """听写出来的一句定稿：（文字, 是不是只说了一半）。换回会话名，再改错字；正等用户说「确认」时不改也不等，免得把意思改反；已经听懂是要打开什么、动电脑的也不等。sharp：听得够准，再改反而改错，还白等一秒。page：从哪个页面说的。"""
    more, text = False, dispatch.fix_names(asr.tidy(raw))
    if not dispatch.pending.current():
        asking = direct.ask(text, *_views.get(page, ()))          # 改错字的时候就开始听懂它要办什么，不等改完
        if not sharp:
            last = next((item['text'] for item in reversed(diary.recent(4)) if item['role'] != 'me'), '')
            fixing = _pool.submit(polish.polish, text, [row['title'] for row in dispatch._everyone()], last)
            if asking:
                wait((asking, fixing), return_when=FIRST_COMPLETED)
            old, text = text, text if asking and asking.done() and direct.quick(asking) else fixing.result()
            direct.same(old, text.rstrip(polish.MORE))
        more, text = text.endswith(polish.MORE) or polish.halfway(text), text.rstrip(polish.MORE)
    diary.heard(raw, text, via)
    return dict(text=text, **(dict(more=True) if more else {}))


def said(text, answer=None, cut='', sent=True, how='当场'):
    """用户说的一句；当场就有回答的一起记。cut：打断了没念完的回答。answer 为 None 是送给前台了，否则前台没听到这句。"""
    for entry in list(_open) if sent else ():      # 他又说了新的：前面还没答的那几句，答案回头才到就不拿出来了
        entry['over'] = True
    diary.add('me', text, **diary.source(text), cut=True if cut else None, failed=None if sent else True, alone=None if answer is None else True)
    if answer:
        _asides.clear()
        diary.add('bot', answer, how=how)


def asked(**where):
    now = time.monotonic()
    _open.append(dict(at=now, seen=now, where=where))


def _entry(after, prompt):
    return next((entry for entry in list(_open) if (entry['where']['after'], entry['where']['prompt']) == (after, prompt)), None)


def _drop(entry):
    _open[:] = [other for other in _open if other is not entry]


def polled(after, prompt):
    """页面来取回答；隔了很久才来的（锁屏回来），耗时就不算了。"""
    entry = _entry(after, prompt)
    if entry:
        entry['late'] = entry.get('late') or time.monotonic()-entry['seen'] >= LEFT_S
        entry['seen'] = time.monotonic()
        entry['over'] = False      # 新的那句不是对它说的，页面又回来等这句


def answered(reply, item, after, prompt, read=True):
    """前台答完记一次；页面会反复来问同一句。read=False：没人来取，代看的；这时他要是已经说了别的，只留底、不显示。有待确认时记真正念的那句，同一待确认项不重复记。"""
    if reply.get('turn') is None or reply.get('busy'):
        return
    with _record_lock:
        entry = _entry(after, prompt)
        _drop(entry)
        pending_id = (item.get('id') if isinstance(item, dict) else None) or (
            reply['pending'].get('id') if isinstance(reply.get('pending'), dict) else None
        )
        stale = not read and not item and bool(entry and entry.get('over'))
        again = read and reply['turn'] in _stale
        if not again and reply['turn'] in _answered or (pending_id and pending_id in _answered_pending):
            return
        _answered[:] = [*_answered[-20:], reply['turn']]
        _stale.intersection_update(_answered)
        (_stale.add if stale else _stale.discard)(reply['turn'])
        if item or not (reply.get('text') or '').strip().startswith('…'):      # 单个句号是在等他说完，不算旁人
            _asides.clear()
        else:
            _asides.append((time.monotonic(), reply['turn']))
        if pending_id:
            _answered_pending[:] = [*_answered_pending[-20:], pending_id]
    text = item['prompt'] if item else reply.get('text') or ''
    worded = bool(re.search(r'\w', text))
    diary.add('bot', text if worded else '', how='前台', ignored=None if worded else True, stale=True if worded and stale else None,
              took=round(time.monotonic()-entry['at'], 1) if entry and not entry.get('late') else None)


def crowded(turn):
    """到这句为止，连着几句都是旁人在说。歇过一次就从头数；同一句断网重问，答的一样。"""
    global _rested
    now = time.monotonic()
    with _record_lock:
        lately = [one for at, one in _asides if now-at < ASIDE_S]
        if len(lately) >= ASIDES and turn == lately[-1]:
            _rested = turn
            _asides.clear()
    return turn is not None and turn == _rested


def left(fetch):
    """说完就锁屏、关页面的，没人来取回答：代它看一眼，答完了照样记下。"""
    now = time.monotonic()
    for entry in list(_open):
        if now-entry['seen'] < LEFT_S:
            continue
        entry['late'] = True
        if fetch(**entry['where'])[0] != 200 or now-entry['at'] > GIVE_UP_S:      # 前台换了，或一直没答
            _drop(entry)


def news(item):
    if item:
        for one in item['ids']:
            _told.setdefault(one, item['text'])


def told(ids):
    """领走要念的结果：没念成会还回去再领，只记第一次。"""
    if _told.get(ids[0]):
        diary.add('news', _told[ids[0]])
    if len(_told) > 200:
        _told.clear()
    _told.update(dict.fromkeys(ids, ''))
