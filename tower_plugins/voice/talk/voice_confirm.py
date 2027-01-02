"""待用户确认的语音派发：同一时刻一条，限时，凭改名保证只被取走一次。"""
import fcntl
import hashlib
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from tower_app.features.web.core import safe_save
from . import ROOT

TTL_S = 120
HELD_S = 1800     # 锁着屏问过、还没定的留这么久
FRESH_S = 30      # 念完这么久以内，「好」「可以」也算是在答它
HEARD_S = 180


def _folder():
    return Path(os.getenv('TOWER_VOICE_CONFIRM_DIR') or ROOT/'.local/voice-confirm')


@contextmanager
def _locked():
    """新建与清空互斥，跨进程有效：前台命令行新建，Tower 服务清空。"""
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder/'.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield folder


def current():
    """最早一条未过期的待确认内容，没有则返回 None；顺带清掉过期的。"""
    live = []
    for path in _folder().glob('*.json'):
        try:
            item = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            continue
        if time.time() < item['expires']:
            live.append(item)
        else:
            path.unlink(missing_ok=True)
    return min(live, key=lambda item: item['expires'], default=None)


def create(turn=None, **fields):
    """挂起一条并返回。已有一条没定的：用户又开口说了新的（turn 不同）就换成新的，并在提示里说清前一条没发；
    同一句话里的第二条、或不是用户说出来的，返回已有那条。并发调用也只会留下一条。"""
    with _locked() as folder:
        old = current()
        if old and (not turn or turn == old.get('turn')):
            return old
        if old and (old['identity'], old['text']) != (fields['identity'], fields['text']):
            fields['prompt'] = '前一条没发。'+fields['prompt']
        for path in folder.glob('*.json'):
            path.unlink(missing_ok=True)
        return _write(folder, dict(fields, turn=turn))


def clear():
    """通话开始、结束或前台开关时作废：上一通的指令不能被下一通的「确认」放行。"""
    with _locked() as folder:
        for path in [*folder.glob('*.json'), *folder.glob('*.tmp'), folder/'.heard', folder/'.ended', folder/'.found']:
            path.unlink(missing_ok=True)


def told(item, held=False, read=True):
    """这条刚念给用户听：记下时间，他接着说的「确认」才算数；长得念不完的（aloud 为 False）不算念过，只能看着屏幕点。
    held：锁着屏念的，有效期从现在起延长，之后不再抢着念。read=False：没念，只是先放着。"""
    with _locked() as folder:
        path = folder/(item['id']+'.json')
        if path.exists():                    # 已被取走或作废的不能复活
            more = dict(held=True, expires=time.time()+HELD_S) if held else {}
            if read and item.get('aloud', True):
                more['asked'] = time.time()
            safe_save.write(path, json.dumps(dict(item, **more), ensure_ascii=False))


def end(said, item=None):
    """记下等确认的那条后来怎样了，附给前台。item：他听过全文、没说发也没说不发的，记个指纹，接着又递上来就不整句重念。"""
    known = dict(known=_mark(json.dumps([item['identity'], item['text']])), full_at=item.get('full_at') or item['asked'], left=item['identity'][0] not in ('mac', 'feishu') and [item['identity'][0], item['text'], item.get('full') or item['prompt']]) if item and item.get('asked') and item.get('aloud', True) else {}
    with _locked() as folder:
        safe_save.write(folder/'.ended', json.dumps(dict(known, said=said, expires=time.time()+HEARD_S), ensure_ascii=False))


def known(identity, text):
    """刚作废的就是这一条、而且他听过全文：返回听全文的时间，隔久了不算。"""
    last = _ended()
    return last['full_at'] if last.get('known') == _mark(json.dumps([identity, text])) and time.time()-last['full_at'] < TTL_S else None


def left():
    """他听过全文、没说发也没说不发就作废的那条带话：[给哪个会话, 内容, 当时念的]；没有或隔久了返回空。"""
    last = _ended()
    return last['left'] if last.get('left') and time.time()-last['full_at'] < TTL_S else None


def _ended():
    try:
        return json.loads((_folder()/'.ended').read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {}


def ended():
    last = _ended()
    return last['said'] if last and time.time() < last['expires'] else ''


def since(item):
    """念给用户听过多久了；没念过算无穷久。"""
    return time.time()-item['asked'] if item.get('asked') else float('inf')


def hear(sent, after, **verdict):
    """记下刚送进前台的用户原话的指纹和几样判定（不存原话）；after 是送之前前台收到的最后一条消息编号。"""
    with _locked() as folder:
        safe_save.write(folder/'.heard', json.dumps(dict(verdict, mark=_mark(sent), after=after, expires=time.time()+HEARD_S), ensure_ascii=False))


def _heard():
    try:
        return json.loads((_folder()/'.heard').read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {}


def turn():
    """用户最近那句话的记号。"""
    return _heard().get('expires')


def older(item):
    """这条是不是用户更早那句话留下的：他已经又说了别的。"""
    return bool(item.get('turn')) and item['turn'] != turn()


def show(verdict, what, value):
    """用户这句话是要打开哪个页面（open）、换成谁的声音（voice）：记在这句话上，页面来取回答时带过去；他又说了别的就不算了。"""
    with _locked() as folder:
        now = _heard()
        if now and all(now.get(key) == verdict.get(key) for key in ('mark', 'after', 'expires')):      # 还是同一句；开页面和换声音可能同时记，互不顶掉
            safe_save.write(folder/'.heard', json.dumps({**now, what: value}, ensure_ascii=False))


def shown(what='open'):
    return _heard().get(what)


def heard(prompts):
    """前台自那以后只收到过用户这一句时返回判定；又收到别的消息、过期或读不到记录都返回 None。"""
    verdict, ids = _heard(), [prompt_id for prompt_id, _ in prompts]
    if not verdict or verdict['after'] not in ids or time.time() >= verdict['expires']:
        return None
    new = prompts[ids.index(verdict['after'])+1:]
    return verdict if len(new) == 1 and _mark(new[0][1]) == verdict['mark'] else None


def _mark(text):
    return hashlib.sha256(text.strip().encode()).hexdigest()


def _write(folder, fields):
    item = dict(fields, id=uuid.uuid4().hex, expires=time.time()+TTL_S)
    safe_save.write(folder/(item['id']+'.json'), json.dumps(item, ensure_ascii=False))
    return item


def claim(pending_id):
    """取走并删除；已被取走、过期或编号不对都返回 None。"""
    if not isinstance(pending_id, str) or not re.fullmatch('[0-9a-f]{32}', pending_id):
        return None
    with _locked() as folder:                # 和 hold 错开，免得取走的又被写回来
        taken = folder/(pending_id+'.taken')
        try:
            taken.with_suffix('.json').rename(taken)
        except FileNotFoundError:
            return None
    item = json.loads(taken.read_text(encoding='utf-8'))
    taken.unlink()
    return item if time.time() < item['expires'] else None
