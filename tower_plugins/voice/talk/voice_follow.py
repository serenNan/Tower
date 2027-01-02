"""语音派出去的会话，和用户选了要听的个人会话：等它停下，念一次结果。只记窗口和名字，不记指令内容。"""
import fcntl
import json
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import safe_save
from . import ROOT, log, voice_brief as brief, voice_judge as judge, voice_names as names, voice_replies

KEEP_S = 6*3600
SAY_S = 600       # 「已经发给他了」这类好消息，隔了这么久就不用念了；没办成的一直留着
SETTLE_S = 4      # 刚写完快照的几秒里可能马上接着干，不急着念
BLIND_S = 20      # 没有状态快照的会话，等这么久再看是否停下
ENGLISH = re.compile(r'[A-Za-z]{2,}(?:\W+[A-Za-z]{2,}){2,}')      # 连着三个词才算成句：数字、版本号、软件名照念
LOOK_S = .2      # 停下的几条该不该念，一轮合起来最多等这么久
_weigher, _weighed, _weigh_lock = ThreadPoolExecutor(2, 'voice-news'), {}, threading.Lock()
SCOPES = ('ask', 'sent', 'wait', 'all')
OWN = ('wait', 'all')      # 这两档连个人会话一起管
MOST_ALWAYS = 6
INTERIM = re.compile(r'^(?:正在(?:运行|跑|启动|等待|执行|测试|审核|排查|处理)|(?:审核会话|子会话)已就绪|已发给.{0,20}(?:审核|复审|执行)|等待.{0,24}(?:结果|结论|回复|审核|跑完|完成))')
INTERIM_MID = re.compile(r'正在独立.{0,6}审核|独立审核(?:收尾中|中)|审核收尾中|马上合并重启|稍等几秒合并重启|等待.{0,12}(?:复核关闭|合并重启|独立审核)')
FINAL = re.compile(r'已合入|已完成|已修复|已重启|已上线|已解决|(?:审核|复审|验收)通过|不通过|失败|报错|阻断')


def _busy_parents(rows):
    by_pane = {row['pane_id']: row for row in rows}
    parents = set()
    for row in rows:
        if not row.get('busy'):
            continue
        cur, seen = row.get('parent_pane'), {row['pane_id']}
        while cur and cur not in seen:
            parents.add(cur)
            seen.add(cur)
            cur = (by_pane.get(cur) or {}).get('parent_pane')
    return parents


def _is_busy(row, busy_parents):
    return bool(row and (row.get('busy') or row['pane_id'] in busy_parents))


def _interim(said, awaiting):
    """还在等后台命令/子会话审核的过渡句不播报；有待用户操作、多行正文或明确结论时绝不过滤。"""
    if brief.todo(awaiting):
        return False
    clean = re.sub(r'[*_`]+', '', str(said or '')).strip()
    if not clean or FINAL.search(clean):
        return False
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    if not lines or len(lines) > 2:
        return False
    first = lines[0]
    if first.startswith('⏳'):
        return True
    if len(first) <= 60 and INTERIM.match(first):
        return True
    return len(clean) <= 80 and bool(INTERIM_MID.search(clean))


def _weigh(item, said):
    good = judge.worth(item['title'], said)
    log(f'{item["pane_id"]} 停下了，'+('没判出来，照念' if good is None else '念' if good else '是途中的，不念'), 0)
    return good is not False


def _worth(item, said, until):
    """个人会话自己停下的：这段话该不该念，照 rules/news.md 判断。最多等到 until，还没判出来返回 None，下一轮再看，不让网页等它；判不出来就念。"""
    key = item['id'], said
    with _weigh_lock:
        weighed = _weighed.get(key)
        if not weighed:
            for old in list(_weighed)[:-50]:
                del _weighed[old]
            weighed = _weighed[key] = _weigher.submit(_weigh, item, said)
    try:
        return weighed.result(max(0, until-time.monotonic()))
    except TimeoutError:
        return None


def _folder():
    return Path(os.getenv('TOWER_VOICE_FOLLOW_DIR') or ROOT/'.local/voice-follow')


def stamp(text):
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return 0


def _items():
    for path in sorted(_folder().glob('*.json')):
        try:
            item = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            continue
        if time.time()-item['since'] < KEEP_S:
            yield item
        else:
            path.unlink(missing_ok=True)


@contextmanager
def _locked():
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder/'.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield folder


def _put(folder, pane_id, title, since, **more):
    item = dict(id=uuid.uuid4().hex, pane_id=pane_id, title=title, since=since, **more)
    safe_save.write(folder/(item['id']+'.json'), json.dumps(item, ensure_ascii=False))


def watch(pane_id, title, session=None):
    """同一会话只跟最后一次派活。"""
    with _locked() as folder:
        for old in list(_items()):
            if old['pane_id'] == pane_id:
                (folder/(old['id']+'.json')).unlink(missing_ok=True)
        _answered(pane_id)
        _put(folder, pane_id, title, time.time(), session=session)


def tell(text, keep=KEEP_S):
    """有一句现成的话要念给用户，不用等哪个会话停下。keep 秒内没人来领就作废。"""
    with _locked() as folder:
        _put(folder, 'tell:'+uuid.uuid4().hex, '', time.time(), say=text, keep=keep)


def _says():
    return [item for item in _items() if item.get('say') and time.time()-item['since'] < item.get('keep', KEEP_S)]


def sent(pane_id, session):
    """这个会话几小时内用语音派过话：它的回答本来就要念给用户听。"""
    if not session:
        return False
    for path in [*_folder().glob('*.json'), *_folder().glob('*.taken')]:
        try:
            item = json.loads(path.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            continue
        if item['pane_id'] == pane_id and item.get('session') == session and not item.get('auto') and time.time()-item['since'] < KEEP_S:
            return True
    return False


def _want(row):
    """在等用户的那件事，连选项一起；没在等是空的。"""
    want = brief.todo(row['awaiting']) if row else None
    return ' '.join(want[0].split()) if want else ''


def _taken(pane_id):
    """这个会话几小时内念过的，新的在前。"""
    found = []
    for path in _folder().glob('*.taken'):
        try:
            item, at = json.loads(path.read_text(encoding='utf-8')), path.stat().st_mtime
        except (FileNotFoundError, ValueError):
            continue
        if item['pane_id'] == pane_id and time.time()-item['since'] < KEEP_S:
            found.append((at, path, item))
    return sorted(found, key=lambda one: one[0], reverse=True)


def _repeated(item, want, row):
    """同一件等他的事上次已经念过、他之后又没回过话：不再念第二遍。"""
    last = _taken(item['pane_id']) if want else []
    if not last or last[0][2].get('want') != want or last[0][2].get('session') != item.get('session'):
        return False
    return not voice_replies.spoke(row['agent'], item.get('session'), last[0][0])


def _note(item, want, saying=()):
    """记下这条念的是哪件等他的事、是哪几句回复；已被别的页面领走就不写，免得又冒出来。要念的比上次多了就换个号，别的页面拿着旧的那份领不走。"""
    new = dict(item, want=want, **(dict(saying=list(saying)) if saying else {}))
    if new == item:
        return item
    if item.get('saying') and item['saying'] != new['saying']:
        new['id'] = uuid.uuid4().hex
    with _locked() as folder:
        path = folder/(item['id']+'.json')
        if path.is_file():
            safe_save.write(folder/(new['id']+'.json'), json.dumps(new, ensure_ascii=False))
            if new['id'] != item['id']:
                path.unlink()
    return new


def _book():
    """每次都念的会话念到哪了 -> {窗口:对话: (名字, 从什么时候起的要念, 念过的那几句的时刻)}。"""
    try:
        return json.loads((_folder()/'.told').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _keep_book(book):
    safe_save.write(_folder()/'.told', json.dumps(book, ensure_ascii=False))


def _tick(item, said=True):
    """这几句念过了；没念成的划掉。要在锁里调。"""
    book, key = _book(), item['pane_id']+':'+str(item.get('session'))
    if not item.get('saying') or key not in book:
        return
    name, start, told = book[key]
    told = sorted(set(told)-set(item['saying']) | (set(item['saying']) if said else set()))
    if len(told) > 60:
        start, told = told[-31], told[-30:]
    _keep_book({**book, key: [name, start, told]})


def _untold(item, row):
    """每次都念的会话还没念过的回复，旧的在前；读不到会话记录返回 None。"""
    _, start, told = _book().get(item['pane_id']+':'+item['session'], ('', item['since'], ()))
    found = voice_replies.recent(row['agent'], item['session'], max(start, time.time()-KEEP_S), limit=20, every=True)
    return found and [one for one in found if one['时刻'] not in told]


def _answered(pane_id):
    """他已经回了话，或那件事不用等他了：以后再问到同一件，照常念。要在锁里调。"""
    for _, path, item in _taken(pane_id):
        if item.get('want') and path.is_file():
            safe_save.write(path, json.dumps(dict(item, want=''), ensure_ascii=False))


def watching():
    return any(True for _ in _items())


def scope():
    """主动播报哪些：ask 问了才念；sent 语音派过话的（没选过按这个）；wait 再加上个人会话停下来等用户的；all 再加上个人会话做完了、出岔子了，途中的小步骤不念。"""
    try:
        chosen = (_folder()/'.scope').read_text(encoding='utf-8')
    except OSError:
        chosen = ''
    return chosen if chosen in SCOPES else 'ask' if (_folder()/'.quiet').exists() else 'sent'


def always():
    """用户点过名、每次回复都要念的会话名；不管选了哪档都念。"""
    try:
        kept = json.loads((_folder()/'.always').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [name for name in kept if isinstance(name, str)] if isinstance(kept, list) else []


def keep_telling(title, on):
    with _locked() as folder:
        name = names.spoken(title)
        kept = [one for one in always() if one != name]
        safe_save.write(folder/'.always', json.dumps([*kept, name] if on else kept, ensure_ascii=False))
        if not on:
            _keep_book({key: one for key, one in _book().items() if one[0] != name})      # 以后再要听，从那时候的算起
        if not on and not kept and scope() not in OWN:      # 谁都不盯了：忙闲记录留着，下回会把旧的当成新结果
            (folder/'.seen').unlink(missing_ok=True)


def _loud(item, kept):
    """他点过名、每次都念的会话的；语音派过话的那条也算。"""
    return not item.get('say') and names.spoken(item['title']) in kept


def set_scope(value):
    if value not in SCOPES:
        raise ValueError(value)
    with _locked() as folder:
        safe_save.write(folder/'.scope', value)
        (folder/'.quiet').unlink(missing_ok=True)
        if value not in OWN:                     # 不再管个人会话：盯着的那些和忙闲记录都不要了
            kept = always()
            if not kept:
                (folder/'.seen').unlink(missing_ok=True)
            for item in list(_items()):
                if item.get('auto') and not _loud(item, kept):
                    (folder/(item['id']+'.json')).unlink(missing_ok=True)


def hushed():
    """选了「问了才念」，眼下也没有非说不可的。"""
    return quiet() and not _says() and not always()      # 点过名的得一直看着它忙没忙，不能等有了结果才去查


def quiet():
    return scope() == 'ask'


def notice(rows):
    """个人会话从在忙变成停下：记一条等着念。只认有编号的，临时开的审核窗口不算；头一次看见只记忙闲，不念以前的。"""
    with _locked() as folder:
        own, kept = scope() in OWN, always()
        if not own and not kept:                 # 查会话的这会儿用户改了主意
            return
        try:
            seen = json.loads((folder/'.seen').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            seen = {}
        held, now, busy_parents, book = {item['pane_id']: item['since'] for item in _items()}, {}, _busy_parents(rows), _book()
        listed = dict(book)
        for row in rows:
            pane = row['pane_id']
            if not (own and row['personal'] and row['id']) and names.spoken(row['title']) not in kept:
                continue
            busy = _is_busy(row, busy_parents)
            pane_key = pane + ':' + row['session'] if row.get('session') else pane
            now[pane_key] = (seen.get(pane_key) or time.time()) if busy else 0
            if names.spoken(row['title']) in kept and row.get('session'):
                book.setdefault(pane_key, [names.spoken(row['title']), held.get(pane) or now[pane_key] or time.time(), []])
                mark = 'last:'+pane_key      # 一两秒就答完的，查的时候没赶上它在忙：靠停下的时刻变了认出来
                now[mark] = (seen.get(mark) or held.get(pane, 0)) if busy or pane in held else row['updated']
                if not busy and not seen.get(pane_key) and seen.get(mark) and row['updated'] > seen[mark] and pane not in held:
                    _put(folder, pane, row['title'], row['updated']-1, auto=True, quick=True, session=row['session'])
            if seen.get(pane_key) and not busy and pane not in held:
                _put(folder, pane, row['title'], seen[pane_key], auto=True, session=row.get('session'))
        if now != seen:
            safe_save.write(folder/'.seen', json.dumps(now))
        if book != listed:
            _keep_book(dict([*book.items()][-50:]))


def _stopped(item, row, busy_parents=()):
    if not row:
        return True
    if _is_busy(row, busy_parents):
        return False
    if row['updated']:
        return item['since'] < row['updated'] <= time.time()-SETTLE_S
    return time.time()-item['since'] > BLIND_S


def _reads(folder):
    try:
        data = json.loads((folder/'.read').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, (int, float))} if isinstance(data, dict) else {}


def read(pane_id, now=None):
    """用户在会话页看过停下来的这一轮：记下看过时刻，不再主动念它；写盘失败静默，不挡会话页打开。"""
    if not pane_id:
        return
    at = time.time() if now is None else now
    try:
        with _locked() as folder:
            if scope() not in OWN and not always() and not any(True for _ in _items()):
                return
            seen = _reads(folder)
            if at <= seen.get(pane_id, 0):
                return
            seen[pane_id] = at
            if len(seen) > 500:
                seen = dict(sorted(seen.items(), key=lambda item: -item[1])[:500])
            safe_save.write(folder/'.read', json.dumps(seen, ensure_ascii=False))
    except OSError:
        return


def news(rows, asked=False):
    """已停下的会话要念的一句话；没有返回 None，多个合成一句。asked：他正问着有没有结果，都说，不挑。"""
    says = _says()
    if says:
        return dict(say=True, ids=[item['id'] for item in says], text='；'.join(item['say'] for item in says))
    by_pane = {row['pane_id']: row for row in rows}
    busy_parents = _busy_parents(rows)
    ready, chosen, reads, until, kept = [], scope(), _reads(_folder()), time.monotonic()+LOOK_S, always()
    for item in _items():
        if item.get('say'):      # 过了时候的现成话，不是哪个会话的结果
            (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
            continue
        row, loud = by_pane.get(item['pane_id']), _loud(item, kept)
        dropped = item.get('auto') and not loud and chosen not in OWN      # 念到一半还回来时，用户已经不要听个人会话了
        if row and item.get('session') and item['session'] != row.get('session'):
            dropped = True
        if not dropped and not _stopped(item, row, busy_parents):
            continue
        want = _want(row)
        if row and not dropped and not want:
            with _locked():
                _answered(item['pane_id'])
        seen_at = reads.get(item['pane_id'], 0)
        already_read = bool(row) and not loud and seen_at >= (row['updated'] or item['since'])      # 点名每次都念的，页面开着也念：他多半没在看屏幕
        if dropped or already_read or item.get('auto') and (not row or chosen == 'wait' and not loud and not brief.todo(row['awaiting'])):      # 已读、没在等用户的、自己关掉的，不念
            (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
            continue
        repeated = _repeated(item, want, row)
        if repeated and item.get('auto') and chosen == 'wait' and not loud:
            (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
            continue
        waits = '' if repeated else row['awaiting'] if row else ''      # 念过的那件不再跟在每句进展后面
        said, fresh = '', []
        if row and item.get('session'):
            fresh = _untold(item, row) if loud else []
            latest = fresh[-1:] or [{}] if loud and fresh is not None else voice_replies.recent(row['agent'], item['session'], item['since'])
            if loud and not fresh and item.get('auto') and (item.get('quick') or fresh is not None and not brief.todo(waits)):      # 只是状态又存了一遍，没说新的
                (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
                continue
            said = latest[0].get('回复', '') if latest else (row['last_line'] if row['updated'] > item['since'] else '')
            if not loud and _interim(said, waits) or repeated and item.get('auto') and not said:
                if item.get('auto'):
                    (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
                continue
            if said and item.get('auto') and not loud and not brief.todo(waits) and not asked:
                good = _worth(item, latest[0].get('全文', said) if latest else said, until)
                if good is None:
                    continue
                if not good:
                    (_folder()/(item['id']+'.json')).unlink(missing_ok=True)
                    continue
            if said and ENGLISH.search(first := brief.shorten(said, 40)) and not re.search('[\u4e00-\u9fff]', first):      # 英文半句念出来听不懂，只说停下了
                said = ''
        waits = waits if said or not row or item.get('auto') else row['awaiting']
        item = _note(item, want, [one['时刻'] for one in fresh or ()])
        ready.append((item, said, waits, [one['回复'] for one in (fresh or ())[-6:-1]]))      # 停下前连着回了几句的，前面没念过的也补上
    if not ready:
        return None
    named = [one for one in ready if _loud(one[0], kept)] if chosen == 'ask' and not asked else []      # 选了「问了才念」：只开口念他点过名的
    ready = named or ready
    ready = ready[:3]  # 其余保留到下一次，不能只念名字就全部领走
    done = [item for item, *_ in ready]
    parts = []
    for item, said, waits, earlier in ready:
        row = by_pane.get(item['pane_id'])
        title = brief.name(item['title'])
        if not row:
            parts.append(title+'已经关了')
            continue
        if not item.get('session'):
            parts.append(title+'停下了' if len(done) == 1 else title)
            continue
        if len(done) > 1 and not said and not earlier and not brief.todo(waits):
            parts.append(title)
        else:
            parts.append(brief.result(title, said, waits, full=len(done) == 1, earlier=earlier))
    text = '；'.join(parts)
    if len(done) > 1:
        waiting = all(item.get('session') and by_pane.get(item['pane_id']) and brief.todo(waits) for item, _, waits, _ in ready)
        text = f'{len(done)}个会话{"在等你" if waiting else "有结果"}：'+text
    links = [
        dict(title=brief.name(item['title']), url=brief.where(item['pane_id']))
        for item in done
        if by_pane.get(item['pane_id'])
    ]
    return dict(ids=[item['id'] for item in done], text=text, **(dict(say=True) if named else {}), **(dict(links=links) if links else {}))


def _valid(ids):
    return all(isinstance(item_id, str) and re.fullmatch('[0-9a-f]{32}', item_id) for item_id in ids)


def take(ids, asked=False):
    """领走要念的结果；选了「问了才念」而用户没问就不给；有任何一条已被别的页面领走就整批不给，免得重复念。没念成要用 back 还回来。"""
    if not _valid(ids):
        return False
    with _locked() as folder:
        if quiet() and not asked and not set(ids) <= {item['id'] for item in [*_says(), *(one for one in _items() if _loud(one, always()))]}:      # 他自己的话送没送到、点过名的会话，选了「问了才念」也要说
            return False
        for old in folder.glob('*.taken'):
            if time.time()-old.stat().st_mtime > KEEP_S:
                old.unlink()
        paths = [folder/(item_id+'.json') for item_id in ids]
        if not paths or not all(path.is_file() for path in paths):
            return False
        for path in paths:
            _tick(json.loads(path.read_text(encoding='utf-8')))
            path.rename(path.with_suffix('.taken'))
        return True


def back(ids):
    """领了却没念成：还回去，由下一次播报重新核对归属后再念；期间又给同一会话派了活就不还。"""
    with _locked() as folder:
        for path in [folder/(item_id+'.taken') for item_id in ids if _valid([item_id])]:
            if not path.is_file():
                continue
            item = json.loads(path.read_text(encoding='utf-8'))
            _tick(item, said=False)
            if any(one['pane_id'] == item['pane_id'] for one in _items()):
                path.unlink()
            else:
                path.rename(path.with_suffix('.json'))
