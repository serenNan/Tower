"""有界投递元数据；202不是TUI提交ACK，原文仅留在浏览器保护副本。"""
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime
from html.parser import HTMLParser
import hashlib
import json
import os
import re
import threading
import time

from tower_app.features.web.core import fail_log
import tower_app.features.web.chat.mirror_draft as mirror_draft
import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_queue_take as queue_take
import tower_app.features.web.chat.mirror_send_proof as proof
import tower_app.features.web.core.mirror_mask as mirror_mask
import tower_app.features.sessions.herdr_cli as pb

LIMIT, TTL, TIMEOUT, IDLE_GRACE, TEXTS = 256, 86400, 60, 15, 64
_records, _guard = OrderedDict(), threading.RLock()
_texts = OrderedDict()  # 请求编号 -> 发出去的全文；只在内存里，取回排队消息要靠它补排，见 mirror_queue_take
_moving = set()  # 正在取回排队消息的会话身份：这期间不翻记录，免得卡片闪成「未确认」
_loaded = False  # 上次看板进程留下的回执读回来没有
ACCEPTED = '已投递终端·待确认'
UNKNOWN = '结果未确认，可能已投递或仍在终端输入框；不要自动重试'


def identity(pane):
    return hashlib.sha256('\0'.join(str(pane.get(k) or '') for k in
                          ('id', 'sid', 'agent', 'terminal_id')).encode()).hexdigest()


def fingerprint(text):
    return hashlib.sha256(' '.join((text or '').split()).encode()).hexdigest()


EMPTY_KEY = fingerprint('')


ATTACH_TAIL = re.compile(r'(?:\n|^)[ \t]*\[附 \d+ 个文件\][\s\S]*$')


def match_key(text):
    """发送端与气泡端共用的匹配键：剥附件行、折空白、取前200字后哈希。

    发送端 text 是「原文 + 空行 + [附 N 个文件] + 路径」，气泡端是「[Image #N]原文 + [附 N 个文件]」，
    两边原文相同但附件形态不同；不归一就永远对不上，卡片会一直停在「结果未确认」。
    只剥独立成行的附件块，避免正文里提到的「[附 N 个文件]」字样把后文一起吃掉。
    """
    return fingerprint(mirror_mask.raw_key(ATTACH_TAIL.sub('', text or ''))[:200])


def proof_key(text):
    """翻会话记录用的键：全文，加上附件个数和非图片附件的路径（图片在记录里只剩 [Image #N]）。
    不遮码：遮了以后只有密码不同的两句话会变成同一句；落盘的只是哈希。"""
    text = mirror_mask.PASTED.sub('', text or '')
    tail = ATTACH_TAIL.search(text)
    names = [x.strip() for x in tail[0].splitlines() if x.strip()] if tail else []
    names = [x for x in names if not re.search(r'\.(?:png|jpe?g|gif|webp)$', x, re.I)]
    body = ' '.join(mirror_mask.ATTACH.sub('', ATTACH_TAIL.sub('', text)).split())
    return ('' if body or len(names) > 1 else proof.BLIND) + fingerprint('\0'.join([body, *names]))


class UserRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.rows = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'div' and 'me' in a.get('class', '').split() and a.get('data-id'):
            self.ids.append(a['data-id'])
            self.rows.append((a['data-id'], a.get('data-send-key', '')))


def cursor(api, pane):
    try:
        from tower_app.features.web.chat.mirror_bubbles import user_ids
        path = api.transcript_path(pane)
        return user_ids(api._messages(path), pane) if path else None
    except Exception:
        fail_log.note()
        return None


def clear():
    global _loaded
    with _guard:
        _records.clear()
        _texts.clear()
        _loaded = True


def _all():
    """全部回执；进程第一次用到时先把落盘的读回来。调用方须持有 _guard。"""
    global _loaded
    if not _loaded:
        _loaded = True
        _records.update((r['id'], r) for r in proof.load())
    return _records


def dismiss(pane, rid, expected=''):
    """用户主动清除本地副本时同步移除服务端回执，避免 24h 内污染后续同文/纯图发送。"""
    if not rid or not re.fullmatch(r'[A-Za-z0-9_-]{12,80}', rid):
        return 400, '请求ID无效'
    if not pane or not pane.get('sid') or expected != identity(pane):
        return 409, '会话身份已变化'
    ident = identity(pane)
    with _guard:
        row = _all().get(rid)
        if row and row['identity'] == ident:
            for group in _unsure([r for r in _records.values() if r['identity'] == ident]):
                if row in group:  # 清掉的可能是到了的、也可能是没到的那张：剩下的不自动收，留给用户看过再清
                    for other in group:
                        other['ambiguous'] = True
            _records.pop(rid, None)
            _texts.pop(rid, None)
            proof.save(_records.values())
    return 200, '已清除'


def _keep_text(rid, text):
    with _guard:
        _texts[rid] = text
        _texts.move_to_end(rid)
        while len(_texts) > TEXTS:
            _texts.popitem(last=False)


def texts():
    with _guard:
        return dict(_texts)


@contextmanager
def moving(pane):
    ident = identity(pane)
    _moving.add(ident)
    try:
        yield
    finally:
        _moving.discard(ident)


def queued(api, pane):
    """本页发出的 -> (记着在排队的, 没记成排队但也没见它被读走的)，都是先发的在前。
    后一种常是发送那一刻恰好没看出它在忙；终端队伍里真有同样的字才能当它在排队。"""
    follow(api, pane, force=True)
    ident = identity(pane)
    with _guard:
        rows = sorted((dict(r) for r in _all().values() if r['identity'] == ident and r['state'] in ('delivered', 'unknown')
                       and r['diagnostic'] != 'read'), key=lambda r: r['at'])
    return [r for r in rows if r['diagnostic'] == 'queued'], [r for r in rows if r['diagnostic'] != 'queued']


def forget(rid):
    """取回的那条不再等送达。"""
    with _guard:
        _records.pop(rid, None)
        _texts.pop(rid, None)
        proof.save(_records.values())


def unsent(rids, sure=True):
    """从队伍里退回来却没补排上的：sure=确定没发出（页面可恢复原文），否则只能算未确认。"""
    with _guard:
        for row in (_all().get(rid) for rid in rids):
            if row:
                row.update(state='rejected' if sure else 'unknown', diagnostic='unknown')
        proof.save(_records.values())


def requeue(api, pane, rid, text):
    """被整批退回的消息原样补排：沿用原编号，送达证据从现在重新算。"""
    pos, line, skip = _mark(api, pane, proof_key(text))
    before = cursor(api, pane)
    with _guard:
        row = _all().get(rid)
        if row is None:
            return 409, '记录已清除'
        row.update(pos=pos, line=line, skip=skip, mark=None, before=before, cursor=before[-1] if before else None,
                   at=time.time(), checked=False, diagnostic='queued', state='requesting')
        row.pop('idle_since', None)
    try:
        code, detail = api.send(pane['id'], text, (), expected=identity(pane))
    except Exception:
        fail_log.note()
        code, detail = 502, UNKNOWN
    with _guard:
        if code != 202:
            row['diagnostic'] = 'unknown'
        return _result(row, code, detail)[:2]


def _reserve(api, pane, text, rid, payload_hash):
    now, ident = time.time(), identity(pane)
    proved = proof_key(text)
    pos, line, skip = _mark(api, pane, proved)
    with _guard:
        if rid in _all():
            return None
        before = cursor(api, pane)
        row = dict(id=rid, pane=pane['id'], identity=ident, key=match_key(text), payload_hash=payload_hash,
                   cursor=(before[-1] if before else None), before=before, at=now,
                   state='requesting', ambiguous=False, checked=False, diagnostic='unknown', proof=proved, pos=pos, line=line, skip=skip)
        same = 'payload_hash' if row['key'] == EMPTY_KEY else 'key'  # 纯附件没有文字可比，看是不是同一份附件
        for other in _records.values():
            if other['identity'] == ident and other[same] == row[same] and other['state'] in ('requesting', 'delivered', 'unknown') and other['diagnostic'] != 'read':
                other['ambiguous'] = row['ambiguous'] = True
        _records[rid] = row
        while len(_records) > LIMIT:
            _records.popitem(last=False)
        proof.save(_records.values())
        return row


def _tracked(pane):
    """能在会话记录里认出刚发的那条：接入插件写了 receipt。"""
    return ai.can(pane, 'receipt')


def _mark(api, pane, proved):
    """发出前记下 (会话记录有多长, 谁在排队, 刚出队的同文)，以后从这里往后翻；取不到时位置是 None，这条不靠翻记录认。"""
    try:
        if not _tracked(pane):
            return None, [], 0
        path = api.transcript_path(pane)
        size = os.path.getsize(path) if path and os.path.exists(path) else 0
        if size and ai.can(pane, 'receipt_waiting'):
            return size, *ai.call(pane, 'receipt_waiting', path, size, proof_key, proved)
        return size, [], 0
    except Exception:
        fail_log.note()
        return None, [], 0


def _result(row, code, detail, *, queued=False):
    row['state'] = 'delivered' if code == 202 else 'unknown' if code >= 500 else 'rejected'
    if code == 202 and queued and row.get('diagnostic') in (None, '', 'unknown'):
        row['diagnostic'] = 'queued'
    proof.save(_records.values())
    label = ACCEPTED if code == 202 else UNKNOWN if code >= 500 else detail
    return code, label, [('X-Send-Id', row['id']), ('X-Send-State', row['state'])]


def dispatch(api, pane, text, rid='', expected='', *, files=(), eligible=None):
    """HTTP入口在现pane锁内快照+单次投递；ID只能拒重复，不能授权身份。"""
    if rid and not re.fullmatch(r'[A-Za-z0-9_-]{12,80}', rid):
        return 400, '请求ID无效', []
    if rid and (not pane or not pane.get('sid') or expected != identity(pane)):
        return 409, '会话身份已变化，未投递；原文保留', []
    if not rid:
        code, detail = api.send(pane['id'] if pane else '', text, files) if files else api.send(pane['id'] if pane else '', text)
        return code, ACCEPTED if code == 202 else detail, []
    with mirror_draft.pane_lock(pane['id']):
        if why := queue_take.stuck(pane):  # 发送入口还会再拦一次；这里先拦是免得占用编号、留下一张假卡片
            return 409, why, []
        payload = json.dumps([text, files], sort_keys=True, ensure_ascii=False).encode()
        payload_hash = hashlib.sha256(payload).hexdigest()
        row = _reserve(api, pane, text, rid, payload_hash)
        if row is None:
            # 同一请求ID重放：不重复投递，但要回报上一次的真实结果，不能把已成功的 202 变成拒绝
            with _guard:
                prev = _records.get(rid)
            if prev is None:
                return 409, '重复请求，未再次投递；请核对会话', []
            if prev['identity'] != expected or prev['payload_hash'] != payload_hash:
                return 409, '请求编号已用于其它会话或内容，未投递', []
            if prev['state'] in ('delivered', 'correlated'):
                return 202, ACCEPTED, [('X-Send-Id', prev['id']), ('X-Send-State', prev['state'])]
            if prev['state'] == 'requesting':
                return 409, '同一请求正在投递中；请稍候核对会话', [('X-Send-Id', prev['id']), ('X-Send-State', prev['state'])]
            return 409, '重复请求，未再次投递；请核对会话', [('X-Send-Id', prev['id']), ('X-Send-State', prev['state'])]
        try:
            options = {'expected': expected}
            if eligible is not None:
                options['eligible'] = eligible
            code, detail = api.send(pane['id'], text, files, **options)
        except Exception:
            fail_log.note()
            code, detail = 502, UNKNOWN
        if code == 202 and ai.fact(pane, 'QUEUE') is not None:
            _keep_text(rid, text)
        with _guard:
            return _result(row, code, detail, queued=(pane.get('status') == '在跑'))


_ANSI = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')
_QUEUE_HINT = re.compile(r'to send immediately|press (?:up|↑) to edit queued messages', re.I)


def _diagnose(pane, row):
    try:
        screen = pb._herdr('pane', 'read', pane['id'], '--source', 'visible', '--ansi')
        is_busy = ai.fact(pane, 'busy', mirror_draft.busy)(screen) or pane.get('status') == '在跑'
        if is_busy and _QUEUE_HINT.search(_ANSI.sub('', screen or '')):
            row['diagnostic'] = 'queued'
            return
        text = ai.fact(pane, 'input_text', mirror_draft.input_text)(screen)
        if text and match_key(text) == row['key']:
            # 会话在跑时输入进队列、终端消化回车拖后：同文还挂在框里就是已排队，会送达，不报未确认
            row['diagnostic'] = 'queued' if _tracked(pane) and is_busy else 'matching_draft'
    except Exception:
        fail_log.note()


def _unsure(rows):
    """还没全到齐的那几组图。一分钟内连着发的算一组，记录里分不清谁是谁：没到齐就都先不算读到，免得没送到的被当成送到了。"""
    pictures = sorted((r for r in rows if r['proof'].startswith(proof.BLIND) and r['state'] != 'rejected'), key=lambda r: r['at'])
    groups = []
    for r in pictures:
        if groups and r['at'] - groups[-1][-1]['at'] <= proof.NEAR:
            groups[-1].append(r)
        else:
            groups.append([r])
    return [group for group in groups if any(r['diagnostic'] != 'read' and r['state'] != 'correlated' for r in group)]


def snapshot(pane, *, diagnose=False):
    """feed复用；最多一个到期Claude/agy记录做一次只读诊断，其余runtime未知。"""
    if not pane:
        return []
    now, ident, check = time.time(), identity(pane), None
    status = pane.get('status') or ''
    with _guard:
        rows = [r for r in _all().values() if r['identity'] == ident and now-r['at'] <= TTL]
        # 会话已离开「在跑」且过宽限期仍未核销：退回 unknown，避免卡片 24h 挂死「排队中」
        decayed = False
        for r in rows:
            if r['diagnostic'] != 'queued' or r['state'] not in ('delivered', 'unknown'):
                r.pop('idle_since', None)
            elif status == '在跑':
                r.pop('idle_since', None)
            elif status:
                since = r.get('idle_since')
                if since is None:
                    r['idle_since'] = now
                elif now - since >= IDLE_GRACE:
                    r['diagnostic'] = 'unknown'
                    r.pop('idle_since', None)
                    decayed = True
        if decayed:
            proof.save(_records.values())
        if diagnose and _tracked(pane):
            check = next((r for r in rows if not r['checked'] and now-r['at'] >= TIMEOUT and r['diagnostic'] not in ('queued', 'read')
                          and r['state'] in ('delivered', 'unknown')), None)
            if check:
                check['checked'] = True
    if check:
        _diagnose(pane, check)
    with _guard:
        unsure = {r['id'] for group in _unsure(rows) for r in group}
        can_now = bool(ai.fact(pane, 'SEND_NOW_KEY', False))
        can_take = ai.fact(pane, 'QUEUE') is not None
        return [{**{k: 'unknown' if k == 'diagnostic' and v == 'read' and r['id'] in unsure else v for k, v in r.items()
                 if k not in ('checked', 'claimed', 'payload_hash', 'proof', 'pos', 'line', 'skip', 'mark', 'idle_since')}, 'send_now': can_now, 'take': can_take} for r in rows]


def follow(api, pane, force=False):
    """翻会话记录：在排队的记 queued（页面显示排队中），会话读到了记 read（页面收掉卡片），取回或没读到的退回 unknown。"""
    if not _tracked(pane) or not force and identity(pane) in _moving:
        return
    now, ident = time.time(), identity(pane)
    with _guard:
        rows = [(r, dict(r)) for r in _all().values() if r['identity'] == ident and r['state'] in ('delivered', 'unknown', 'correlated')
                and r['diagnostic'] != 'read' and r['pos'] is not None and now-r['at'] <= TTL]
        taken = {r.get('mark') for r in _records.values() if r['identity'] == ident}
        taken_keys = {(r.get('mark'), r['key']) for r in _records.values() if r['identity'] == ident and r.get('mark') is not None}
    news = []
    try:
        path = api.transcript_path(pane) if rows else None
        for r, was in rows if path and os.path.exists(path) else ():
            if ai.can(pane, 'receipt_waiting'):
                new, seen = ai.call(pane, 'receipt', path, was, proof_key, EMPTY_KEY, taken)
                taken.add(new.get('mark'))
            else:
                new, seen = ai.call(pane, 'receipt', path, was, match_key, EMPTY_KEY, taken_keys)
                if new.get('mark') is not None:
                    taken_keys.add((new['mark'], was['key']))
            news.append((r, was, new, seen))
    except Exception:
        fail_log.note()
        return
    with _guard:
        read = False
        for r, was, new, seen in news:
            # 另一个页面同时在翻、已经记过的不覆盖；刚发的先让页面自己对上气泡，免得卡片先收掉、真消息晚一拍才出现
            if r['pos'] == was['pos'] and r['diagnostic'] != 'read' and not (seen and now-r['at'] < proof.AFTER):
                r.update(new)
                read = read or r['diagnostic'] == 'read'
        if read:
            proof.save(_records.values())


def observe(pane, data):
    parser = UserRows()
    for item in data.get('msgs') or []:
        parser.feed(item.get('html', ''))
    with _guard:
        rows = [r for r in _all().values() if r['identity'] == identity(pane)]
        claimed = {r.get('match') for r in rows if r.get('match')}
        for r in rows:
            claimed.update(r.get('claimed') or ())
        now = time.time()
        # 过期的旧图不算数也不再认领，不然会一直挡着后面的图、或把它的气泡抢走
        active_empty = sum(1 for r in rows if r['key'] == EMPTY_KEY and r['state'] in ('requesting', 'delivered', 'unknown') and now-r['at'] <= TTL)
        for row in rows:
            if row['ambiguous'] or row['before'] is None or row['state'] not in ('delivered', 'unknown'):
                continue
            if row['key'] == EMPTY_KEY and (active_empty > 1 or now-row['at'] > TTL):
                continue  # 不止一张图没认：气泡看不出是谁的，不按先后猜，由翻会话记录去认
            matches = [bid for bid, key in parser.rows if key == row['key'] and bid not in row['before']]
            if len(matches) == 1 and matches[0] not in claimed:
                row['state'], row['match'] = 'correlated', matches[0]
                claimed.add(matches[0])
            elif row['key'] == EMPTY_KEY and active_empty == 1 and matches and all(m not in claimed for m in matches):
                # 纯附件消息在转写中常拆成多个空 key 气泡（图片块 + [附 N 个文件] 文本块）：
                # 仅当本会话当前仅有 1 条待确认纯附件请求时认领整组新增气泡，避免误判歧义。
                row['state'], row['match'], row['claimed'] = 'correlated', matches[0], list(matches)
                claimed.update(matches)
            elif matches and row['key'] != EMPTY_KEY:  # 图片的气泡已被前一张认走：不算歧义，接着等
                row['ambiguous'] = True


def augment(api, pane, data, *, diagnose=False):
    if data and pane:
        observe(pane, data)
        follow(api, pane)
        data['send_identity'] = dict(pane=pane['id'], sid=pane.get('sid') or '',
                                     key=identity(pane), runtime=pane.get('agent') or '')
        data['send_receipts'] = snapshot(pane, diagnose=diagnose)
    return data
