import functools
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlsplit

from tower_plugins.voice.talk import ROOT, cast, log, operation
from tower_plugins.voice.talk import voice_asr as asr
from tower_plugins.voice.talk import voice_bridge as bridge
from tower_plugins.voice.talk import voice_diary as diary
from tower_plugins.voice.talk import voice_direct as direct
from tower_plugins.voice.talk import voice_dispatch as dispatch
from tower_plugins.voice.talk import voice_front_ctl as front
from tower_plugins.voice.talk import voice_brief as brief
from tower_plugins.voice.talk import voice_names as names
from tower_plugins.voice.talk import voice_phone as phone
from tower_plugins.voice.talk import voice_tune as tune
from tower_plugins.voice.talk import voice_wake as wake
from tower_plugins.voice.talk import voice_web_audio as audio
from tower_plugins.voice.talk.cast import switch
from tower_app import local_config
from tower_app.features.web.chat import mirror_send
from tower_app.features.web.core import mirror_heavy_guard as heavy_guard
from tower_app.features.web.core.mirror_csp import CSP_BOARD
from tower_app.features.web.core.mirror_tunnel_auth import is_public_request
from . import mirror_voice_ball as ball, mirror_voice_far as far, mirror_voice_record as record


_active = None   # 正在听和念的那个页面；服务重启后由它重新登记
_talking = (None, 0)   # 谁在念、估计念到几时
_seen = 0        # 占着的页面上次来刷新的时间
_BOOT = time.time()
_active_touched = 0
GONE_S = 12      # 这么久没来刷新就当它关了
NOTES = dict(hold='停下', go='接着念', kept='没停', hitch='重接音频设备', island='灵动岛', dictate='手机听写没成', model='手机模型没听成', mac='电脑听写没赶上', sound='放音', wrap='周围有响声，替他收尾', flap='框半分钟里弹了好几次', aside='它在想时又听到一句', mic='麦克风', reach='念着时收到的声音（千分之几）')
PHONE_EARS = dict(exact='手机千问', polish='手机轻量模型')
YIELD = 5.5   # 被接管的页面最晚下一次刷新（5 秒）就会停下


def hints(rows=None):
    """听写时照着听的词：常用词、声音名和现有会话名。"""
    mine = [word for word in re.split(r'[,，、\s]+', local_config.get('TOWER_VOICE_HINTS')) if word]
    return [*names.HINTS, *mine, *cast.called(), *(names.spoken(row['title']) for row in (dispatch._everyone() if rows is None else rows))]


def heard_elsewhere(page):
    """两个窗口同时开着时只收一边的录音，免得一句话派两次、互相听见播报。"""
    return bool(_active and page and page != _active)


def _reply(handler, code, data):
    return handler.reply(code, json.dumps(data, ensure_ascii=False), 'application/json', csp=CSP_BOARD)


def _pending(item):
    return item and {**{key: item[key] for key in ('id', 'name', 'text')}, **(dict(mac=True) if item.get('identity', [''])[0] == 'mac' else {})}      # mac：等着点电脑上的按钮，不是发给会话


def _locked(handler):
    """手机锁着屏，由 App 自己来问的。"""
    return handler.headers.get('X-Voice-Locked') == '1'


def _here(handler):
    """是这台电脑自己的页面在问；手机直连是局域网地址，从外网绕进来的带着转发标记。"""
    return handler.client_address[0] in ('127.0.0.1', '::1') and not is_public_request(handler.headers)


def _news(pane):
    """网页前台空闲时要念的结果；电话前台由接听线程念。读取失败不影响整页状态。"""
    if not pane or pane.get('channel') != 'web' or pane.get('agent_status') in ('working', 'busy', 'running'):
        return None
    try:
        item = dispatch.news()
        record.news(item)
        return item
    except RuntimeError as error:
        log('结果播报失败 '+type(error).__name__, -1)
        return None


def forbidden(handler):
    return _reply(handler, 403, dict(ok=False, error='请刷新语音页'))


CROWDED = '旁边有人说话，我先歇着，叫声小克就回来'
RESUME = '。要接着测就说「继续测」'


def _to_front(pane, text, cut, at, on, voice, locked, asker, still, testing=None):
    """把用户这句送进前台。testing：正测着的测试单，这句是他对其中一步点了头。"""
    sent = dispatch.compose(text, cut[:300], pane, at, on, voice, locked)
    dispatch.hear(text, sent, desk=far.is_desk(asker), locked=locked)
    if testing:
        dispatch.testbox.begin(testing['id'], dispatch.pending.turn())
    front.touch()
    reply = audio.latest_reply(pane)
    # 自己开的专用窗口，没有别人的草稿和确认框，不用先读几遍屏幕认输入框
    target = dict(pane, id=pane['pane_id'], sid=front.sid(pane), agent='voice')
    status, message = mirror_send.send(target, sent, still_current=lambda: dispatch._current(pane) and still())
    if not testing or 200 <= status < 300:             # 测试里那步没送进去的，由外面照常念结果、照常记
        record.said(text, None, cut, sent=200 <= status < 300)
    if 200 <= status < 300:
        dispatch.knows(pane)
        record.asked(pane_id=pane['pane_id'], after=reply.get('last_id'), prompt=text)
    return status, dict(ok=200 <= status < 300, status=status, message=message,
                        turn=reply.get('turn'), after=reply.get('last_id'), pane_id=pane['pane_id'])


def _web(action, text=None, pane_id=None, after=None, prompt=None, page=None, at=None, on=None, cut='', voice=None, locked=False, read=True, asker=None):
    """read=False：没人来取的回答由系统代看一眼，没有念给用户听。asker：哪个页面来问的。"""
    with front.LOCK:
        pane = front.find_front_pane()
        if not pane or pane.get('channel') != 'web':
            return 409, dict(ok=False, error='请先开启网页前台')
        if not pane_id or pane_id not in (pane['pane_id'], pane.get('was')):      # was：页面还没刷新，前台刚自动换过新
            return 409, dict(ok=False, error='语音前台已切换，请刷新页面')
        if action == 'reply':
            reply, item = audio.latest_reply(pane, after=after, prompt=prompt), dispatch.pending.current()
            if locked:
                reply.pop('step', None)                # 里面有会话名
            # 有待确认时念固定的目标和原文，不念模型的转述，也不等它转述完；是更早那句留下、还没念过的，等这句答完接在后面念
            late = bool(item and dispatch.pending.older(item))
            asking = item and not item.get('held') and not (late and (reply.get('busy') or reply.get('turn') is None))        # 锁屏时已经念过、先放着的不再抢着念
            if asking:
                answer = late and brief.shorten(reply.get('spoken'), max(0, min(100, 200-len(item['prompt']))))      # 念得太长会截掉后半句，那条就等于没念
                said = ' '.join(filter(None, [answer, item['prompt']]))
                if locked or not item.get('asked'):
                    dispatch.pending.told(item, held=locked, read=read)
                reply = dict(reply, spoken=said, pending=_pending(item), busy=False, turn=reply.get('turn') or 'confirm-'+item['id'])
            reply = dict(reply, **{what: value for what in ('open', 'far', 'voice', 'wake') if (value := dispatch.pending.shown(what)) is not None})      # 前台替用户开的会话、换的声音和开口方式
            reply = far.settle(reply, asker, item['prompt'] if asking else '')
            said = reply['spoken'] if asking else ''
            record.answered(reply, dict(id=item['id'], prompt=said) if asking else None, after, prompt, read)
            if read and not asking and record.crowded(reply.get('turn')):
                log('连着几句都是旁人在说，先歇着', 0)
                reply.update(restOnce=True, spoken=CROWDED)
            return 200, reply
        still = lambda: not heard_elsewhere(page)      # 听完后被别的窗口接走：这句不发，也不当确认；投递前还会再问一次
        if not still():
            return 200, dict(ok=True, elsewhere=True)
        way = wake.handle(text)                        # 切到叫小克才理、或直接说：网页自己记着
        if way:
            record.said(text, way['spoken'], cut)
            return 200, dict(ok=True, handled=True, pending=_pending(dispatch.pending.current()), **way)
        last = tune.content(diary.recent())
        picked = switch.handle(text, last, voice, audio.at_once, bool(dispatch.pending.current()))
        if picked:                                     # 换成谁的声音：网页自己换、自己记着
            record.said(text, picked['spoken'], cut)
            return 200, dict(ok=True, handled=True, pending=_pending(dispatch.pending.current()), **picked)
        tuned = tune.handle(text, last)      # 大声点、慢点、再说一遍：不算说了别的事，等确认的那条还在
        if tuned:
            item = dispatch.pending.current()
            if cut and 'tune' in tuned:                       # 念到一半嫌声音小：调好接着念剩下的
                tuned.update(spoken='好。'+cut, **({'full': tuned['full']+'。'+cut} if 'full' in tuned else {}))
            elif 'tune' not in tuned and not item and tuned['spoken'].endswith('确认吗？'):
                tuned['spoken'] = '刚才那条已经过期，要办就再说一遍'
            record.said(text, tuned['spoken'], cut, how=tune.HOW if 'tune' in tuned else '当场')
            return 200, dict(ok=True, handled=True, pending=_pending(item), **tuned)
        waiting, decided = dispatch.pending.current(), dispatch.decide(text, still, locked, bool(cut), bool(cut and direct.HUSH.fullmatch(text)))
        if decided:
            testing = dispatch.carry_on(waiting, decided)
            if testing:                                # 测试单里的一步点了头：送给前台接着测；送不进去就照常念结果
                try:
                    status, sent = _to_front(pane, text, cut, at, on, voice, locked, asker, still, testing)
                except (RuntimeError, OSError) as error:
                    log('接着测没送进前台 '+type(error).__name__, -1)
                    sent = dict(ok=False)
                if sent['ok']:
                    return status, sent
                decided += RESUME
            record.said(text, decided, cut)
            return 200, dict(ok=True, handled=True, pending=_pending(dispatch.pending.current()), spoken=decided)
        if cut and direct.HUSH.fullmatch(text):
            record.said(text, '', cut)                    # 没有在等确认的（有的话 decide 已经问清），就是叫它别念了
            return 200, dict(ok=True, handled=True, spoken='')
        dropped = lambda: f'前一条没{dispatch.doing(waiting)}。' if waiting and (dispatch.pending.current() or {}).get('id') != waiting['id'] else ''      # 他没点头就说了别的，那条作废了：得让他知道
        item = dispatch.asked(text, still)
        if item:                                      # 没念出声由页面用 told 还回来
            spoken = dropped()+item['text']
            record.said(text, spoken, cut)
            return 200, dict(ok=True, handled=True, spoken=spoken, ids=item['ids'])
        done = direct.handle(text, at, on, still, locked, heard=bool(page))      # 照规则文档听懂了要办什么：当场办，不经过前台
        if done:
            done = far.place({key: value for key, value in done.items() if key != 'ok'}, asker)
            item = dispatch.pending.current()
            if item and done['spoken'] == item['prompt']:
                dispatch.pending.told(item, held=locked)
            if not done['spoken'].startswith('前一条没'):
                done['spoken'] = dropped()+done['spoken']
            record.said(text, done['spoken'], cut)
            return 200, dict(ok=True, handled=True, pending=_pending(item), **done)
        return _to_front(pane, text, cut, at, on, voice, locked, asker, still)


def _voice_dir():
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT / '.local')


def _desk_muted():
    """电脑端播报是否静音：True/False，从未设过返回 None（便于升级时保留电脑端已有本地静音）。"""
    try:
        raw = (_voice_dir() / 'voice-desk-muted').read_text(encoding='utf-8').strip()
    except OSError:
        return None
    return True if raw == '1' else False if raw == '0' else None


def _set_desk_muted(on):
    path = _voice_dir() / 'voice-desk-muted'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('1' if on else '0', encoding='utf-8')


def _desk_wake():
    """电脑端开口方式：''(实时) / '1'(唤醒) / 'once'(休眠)，从未设过返回 None。"""
    try:
        raw = (_voice_dir() / 'voice-desk-wake').read_text(encoding='utf-8').strip()
    except OSError:
        return None
    return '' if raw == '0' else raw if raw in ('1', 'once') else None


def _set_desk_wake(val):
    path = _voice_dir() / 'voice-desk-wake'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('0' if val == '' else val, encoding='utf-8')


def _restarting():
    """重启脚本写入的公告；只认本进程启动后写的、未过期的，重启后的新进程自然忽略旧公告。"""
    try:
        data = json.loads((_voice_dir() / 'voice-restarting.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('id'), str) or not data['id']:
        return None
    now = time.time()
    return data['id'] if data.get('at', 0) >= _BOOT and data.get('until', 0) > now else None


def _ack_restarting(rid):
    if not rid:
        return
    try:
        (_voice_dir() / 'voice-restarting.ack').write_text(rid, encoding='utf-8')
    except OSError:
        pass


def _holder(page):
    """谁在用语音；它自己来问就续上，太久没来就当没人。"""
    global _seen, _active_touched
    now = time.monotonic()
    if page and page == _active:
        _seen = now
        if now - _active_touched >= 3:
            _active_touched = now
            try:
                folder = _voice_dir()
                folder.mkdir(parents=True, exist_ok=True)
                (folder / 'voice-active').touch()
            except OSError:
                pass
    return _active if now - _seen < GONE_S else None


@operation
def get(handler, path, tok):
    if path == '/voice':
        from .mirror_voice_page import page
        handler.reply(200, page(tok), csp=CSP_BOARD)
        return True
    if path == '/voice/ball':                # Mac 版 Tower 悬浮在别的软件上面的那颗小球
        from .mirror_voice_float import page
        handler.reply(200, page(tok), csp=CSP_BOARD, inject_ui=False)      # 提醒弹层会盖住整个小窗
        return True
    if path == '/voice/log':
        from .mirror_voice_diary_ui import page
        day = (parse_qs(urlsplit(handler.path).query).get('day') or [''])[0]
        handler.reply(200, page(day), csp=CSP_BOARD)
        return True
    if path == '/voice/style':
        _reply(handler, 200, dict(ok=True, styles=cast.styles()))
        return True
    if path == '/voice/rules':
        from .mirror_voice_rules_ui import listed
        _reply(handler, 200, dict(ok=True, rules=listed()))
        return True
    if path == '/voice/cue':
        from .mirror_voice_cue import sound
        data = sound((parse_qs(urlsplit(handler.path).query).get('name') or [''])[0])
        handler.reply(*((200, data, 'audio/wav') if data else (404, '没有提示音', 'text/plain; charset=utf-8')), extra=[('Cache-Control', 'private, max-age=3600')])
        return True
    if path == '/voice/pocket.js':           # 手机 App 锁屏后接着跑的那份；每次锁屏现取，改了马上生效
        from .mirror_voice_pocket import script
        handler.reply(200, script(), 'text/javascript; charset=utf-8', extra=[('Cache-Control', 'no-cache')])
        return True
    if path == '/voice/mini.js':
        from . import mirror_voice_mini as mini
        handler.reply(200, mini.JS, 'text/javascript; charset=utf-8', extra=[('Cache-Control', 'private, max-age=31536000, immutable')])
        return True
    try:
        if path == '/voice/reply':
            qs = parse_qs(urlsplit(getattr(handler, 'path', '') or '').query)
            pid = (qs.get('pane_id') or [''])[0]
            if not pid or not re.fullmatch(front.PANE_RE, pid):
                return _reply(handler, 400, dict(ok=False, error='缺少语音前台标识'))
            after = (qs.get('after') or [None])[0]
            prompt = (qs.get('prompt') or [None])[0]
            record.polled(after, prompt)
            _holder(handler.headers.get('X-Voice-Page'))      # 还在等回答就还在用，页面被挡住了也一样
            code, payload = _web('reply', pane_id=pid, after=after, prompt=prompt, locked=_locked(handler), asker=handler.headers.get('X-Voice-Page'))
            if code == 200 and (rid := _restarting()):
                payload = dict(payload, restarting=rid)
            return _reply(handler, code, payload)
        page = handler.headers.get('X-Voice-Page')
        if path == '/voice/summary':
            data = dispatch.summary()
        elif ask := re.search(r'[?&]rival=([01])&wait=(\d{1,2})(&|$)', handler.path):      # 听着的页面挂着等：别的输入法一开、一关马上告诉它
            from tower_plugins.voice.talk import voice_rivals
            data = dict(rival=voice_rivals.wait(ask[1] == '1', min(int(ask[2]), 20)))
        elif 'far=1' in urlsplit(handler.path).query:      # 看得见的电脑页面报一声、问要不要翻：几秒一次，别的都不查
            desk = re.search(r'[?&]desk=(\d{1,5}|gone)(&|$)', handler.path)
            if desk and page:
                far.seen(page, None if desk[1] == 'gone' else int(desk[1]))
            data = dict(go=far.take(page), near=far.near(_holder(page)), desk=_here(handler), desk_muted=_desk_muted(), desk_wake=_desk_wake())
        else:
            with front.LOCK:
                rows = front.panes()
                pane = front.find_front_pane(rows)
                crashed = not pane and front.crashed(rows)
            if pane and pane.get('channel', 'phone') == 'phone':
                phone.ensure()
            elif pane:
                front.renew_later(pane)
                audio.windows.resume()
                record.left(functools.partial(_web, 'reply', read=False))
            from .mirror_voice_mini import BUILD
            data = dict(build=BUILD, active=_holder(page), crashed=crashed, listening=phone.listening(),
                        pending=_pending(dispatch.pending.current()), pane_id=pane and pane['pane_id'], running=bool(pane),
                        channel=pane and pane.get('channel','phone'), news=_news(pane), tell=not dispatch.follow.quiet(), scope=dispatch.follow.scope(),
                        windows=audio.windows.state(), hear=asr.windows.place(), desk=_here(handler), desk_muted=_desk_muted(), desk_wake=_desk_wake())
            if rid := _restarting():
                data['restarting'] = rid
            if 'mini=1' not in urlsplit(handler.path).query:      # 圆钮用不着电话桥状态和对话记录
                data.update(bridge.status(), log=diary.recent() if pane else [])
        _reply(handler, 200, data)
    except RuntimeError as error:
        _reply(handler, 503, dict(ok=False, error=str(error)))
    return True


def _action(action, body, locked=False, asker=None, here=False):
    global _active, _seen
    bad = 400, dict(ok=False, error='请检查请求内容')
    if not isinstance(body, dict):
        return bad
    if action in ('talk','tts'):
        text, voice = body.get('text'), body.get('voice','xiaoyi')
        if not isinstance(text,str) or not text.strip():
            return bad
        if action == 'talk':
            pid = body.get('pane_id')
            if body.keys() - {'page', 'at', 'on', 'cut', 'voice'} != {'text', 'pane_id'} or not isinstance(voice, str) or voice not in audio.VOICES or not all(isinstance(body.get(key, ''), str) for key in ('cut', 'on')) \
                    or not all(isinstance(item, str) and re.fullmatch(front.PANE_RE, item) for item in (pid, body.get('at', pid))):
                return bad
            code, data = _web(action, text.strip(), pane_id=pid, page=body.get('page'), at=body.get('at'), on=body.get('on', '')[:80], cut=body.get('cut', '')[:4000], voice=body.get('voice'), locked=locked, asker=asker)
            if code == 200 and here and isinstance(data, dict) and isinstance(data.get('outputMuted'), bool):
                try:
                    _set_desk_muted(data['outputMuted'])
                except OSError as error:
                    log('电脑端静音同步失败 '+type(error).__name__, -1)
            if code == 200 and here and isinstance(data, dict) and isinstance(data.get('wake'), bool):
                try:
                    _set_desk_wake('1' if data['wake'] else '')
                except OSError as error:
                    log('电脑端模式同步失败 '+type(error).__name__, -1)
            return code, data
        how = {key: tune.fit(body[key], key) for key in tune.RANGE if key in body}
        if body.keys() - {'text', 'voice', 'more', *tune.RANGE} or body.get('more', True) is not True or None in how.values() or not isinstance(voice,str) or voice not in audio.VOICES:
            return bad
        data, mime, other = audio.speak(text, voice=voice, **how)
        return (200, data, mime, *[('X-Voice-Stand-In', '1')]*other) if data else (503, dict(ok=False, error='语音合成不可用'))
    if action == 'ready':                    # 他正看着哪：听懂他的话要用，等不到他说完
        at, on = body.pop('at', None), body.pop('on', None)
        if all(one is None or isinstance(one, str) for one in (at, on)):
            record.saw(asker, at, on and on[:80])
    if action == 'ready' and body == {'early':True}:      # 刚开麦还没说话：Windows 那头要装几秒，先叫起来；这台电脑的等开口再装
        asr.windows.warm()
        return 200, dict(ok=True)
    if action == 'ready':                    # 用户刚开口：趁他说话把识别、合成和会话名单备好
        voice = body.get('voice')
        how = {key: tune.fit(body[key], key) for key in tune.RANGE if key in body}
        if body.keys() - {'voice', 'typed', 'phone', 'mac', *tune.RANGE} or None in how.values() or body.get('phone', True) is not True or body.get('mac', True) is not True \
                or not (voice is None or isinstance(voice, str) and voice in audio.VOICES):
            return bad
        sharp = asr.sharp()
        if not body.get('typed') and ('phone' not in body or 'mac' in body and sharp):      # 手机 App 自己听写的，电脑不装识别模型
            asr.rouse()
        if voice:
            audio.prepare(voice, **how)
        if 'phone' in body:
            ball.look()                      # 重启后头一次锁屏就要用，先画着
        rows = dispatch._everyone()          # 归属首次要算两三秒，算好的后面几步接着用
        return 200, dict(ok=True, names=hints(rows), sharp=sharp) if 'phone' in body else dict(ok=True)
    if action == 'heard':                    # 手机 App 听写好的一句：和电脑听写走同样的归属核对和纠名
        by = body.get('model')               # 手机上的模型听的：千问听得够准，不再改字
        if body.keys() - {'model'} != {'text', 'page'} or not isinstance(body['text'], str) or not body['text'].strip() or by not in (None, *PHONE_EARS):
            return bad
        if heard_elsewhere(body['page']):
            return 200, dict(ok=False, quiet=True, elsewhere=True)
        return 200, dict(ok=True, **record.settle(body['text'].strip(), PHONE_EARS.get(by, '手机听写'), by == 'exact', body['page']))
    if action == 'ear':
        if body.keys() - {'leave'} != {'page'} or not isinstance(body['page'], str) or not re.fullmatch(r'\w{1,20}', body['page']) \
                or body.get('leave', True) is not True:
            return bad
        if 'leave' in body:                  # 页面切走了，主动让出来；只能让自己占的
            _active = None if _active == body['page'] else _active
            return 200, dict(ok=True)
        _active, _seen, (talker, until) = body['page'], time.monotonic(), _talking
        return 200, dict(ok=True, wait=0 if talker == _active else round(max(0, min(YIELD, until-time.monotonic())), 1))
    if action == 'confirm':
        if body.keys() != {'id', 'accept'} or not isinstance(body['id'], str) or not isinstance(body['accept'], bool):
            return bad
        waiting = dispatch.pending.current()
        code, data = (dispatch.confirm if body['accept'] else dispatch.cancel)(body['id'])
        if waiting and waiting['id'] == body['id'] and dispatch.carry_on(waiting, data.get('spoken') or ''):
            data = dict(data, spoken=data['spoken']+RESUME)      # 点按钮的前台听不到，要他开口才接得上
        diary.add('me', '（点了确认）' if body['accept'] else '（点了取消）', alone=True)      # 没送到前台
        diary.add('bot', data.get('spoken') or data.get('error') or '没有办成', how='当场')
        return code, data
    if action == 'told':
        ids = body.get('ids')
        if body.keys() - {'ids', 'back'} or not isinstance(ids, list) or not ids or not all(isinstance(item, str) for item in ids) \
                or body.get('back', True) is not True:
            return bad
        if 'back' in body:
            dispatch.follow.back(ids)
            return 200, dict(ok=True)
        taken = dispatch.follow.take(ids)
        if taken:
            record.told(ids)
        return 200, dict(ok=True, taken=taken)
    if action == 'note':                     # 手机上念着念着停了、接上了：只记第几秒和原因，好查卡顿
        what, why, at, ms = body.get('what'), body.get('why'), body.get('at'), body.get('ms', 0)
        if body.keys() - {'ms'} != {'what', 'why', 'at'} or not isinstance(what, str) or what not in NOTES or not isinstance(why, str) or not re.fullmatch({'sound': r'\w{1,60}', 'island': r'[\w，]{1,60}'}.get(what, r'\w{1,20}'), why) \
                or not all(type(n) in (int, float) and 0 <= n < 1e6 for n in (at, ms)):
            return bad
        log(f'{NOTES[what]}：{why}，这句录了 {at:.1f} 秒' if what == 'wrap' else f'{NOTES[what]}：{why}' if what in ('flap', 'aside', 'mic') else f'{NOTES[what]}：{why}，等了 {at:.1f} 秒' if what in ('dictate', 'model', 'mac') else f'{NOTES[what]}：{why}，收了 {at:.1f} 秒' if what == 'reach' else f'念到 {at:.1f} 秒{NOTES[what]}：{why}' + (f'，停了 {ms/1000:.1f} 秒' if what == 'go' else ''), 0)
        return 200, dict(ok=True)
    if action == 'news':                     # 主动播报哪些会话的结果
        tell = body.get('tell')
        if body.keys() != {'tell'} or not isinstance(tell, bool) and tell not in dispatch.follow.SCOPES:
            return bad
        dispatch.follow.set_scope(tell if isinstance(tell, str) else 'sent' if tell else 'ask')      # 旧页面只会说开、关
        return 200, dict(ok=True)
    if action == 'style':                    # 改一个声音的风格
        if body.keys() != {'voice', 'text'} or not all(isinstance(value, str) for value in body.values()) or body['voice'] not in cast.CAST:
            return bad
        if len(body['text'].strip()) > cast.LIMIT:
            return 400, dict(ok=False, error=f'太长了，最多 {cast.LIMIT} 字')
        try:
            return 200, dict(ok=True, text=cast.restyle(body['voice'], body['text']))
        except OSError as error:
            log(f'改人设 {body["voice"]} 没存下 {type(error).__name__}', -1)
            return 503, dict(ok=False, error='没存下，电脑上写不进去')
    if action == 'hear':                     # 电脑听写放在哪台电脑上跑
        if body.keys() != {'where'} or body['where'] not in ('windows', 'mac') or not asr.windows.place():
            return bad
        asr.windows.choose(body['where'])
        return 200, dict(ok=True)
    if action == 'mute':                     # 电脑端播报远程静音：手机端、网页端、悬浮小球、指令共用
        if body.keys() - {'local'} != {'muted'} or not isinstance(body['muted'], bool) or not isinstance(body.get('local', False), bool):
            return bad
        if body.get('local') and not here:   # 别的电脑同步自己的本机静音：不误改这台电脑
            return 200, dict(ok=True, desk_muted=_desk_muted())
        try:
            _set_desk_muted(body['muted'])
        except OSError as error:
            log('电脑端静音没存下 '+type(error).__name__, -1)
            return 503, dict(ok=False, error='没存下，电脑上写不进去')
        log('电脑端播报'+('已静音' if body['muted'] else '已取消静音'), 0)
        return 200, dict(ok=True, desk_muted=body['muted'])
    if action == 'wake':                     # 电脑端开口方式同步：防本地存储卡死时切不动
        if body.keys() - {'local'} != {'wake'} or body['wake'] not in ('', '1', 'once') or not isinstance(body.get('local', False), bool):
            return bad
        if body.get('local') and not here:   # 别的电脑同步自己的本机模式：不误改这台电脑
            return 200, dict(ok=True, desk_wake=_desk_wake())
        try:
            _set_desk_wake(body['wake'])
        except OSError as error:
            log('电脑端模式没存下 '+type(error).__name__, -1)
            return 503, dict(ok=False, error='没存下，电脑上写不进去')
        log('电脑端开口方式：'+{'': '实时模式', '1': '唤醒模式', 'once': '休眠'}[body['wake']], 0)
        return 200, dict(ok=True, desk_wake=body['wake'])
    if action in ('mode', 'speak'):
        key, switch = ('wake', bridge.set_mode) if action == 'mode' else ('on', bridge.set_speak)
        if not isinstance(body.get(key), bool):
            return bad
        result = switch(body[key])
    elif action == 'start':
        channel = body.get('channel','phone')
        if body.keys() - {'channel'} or channel not in ('web','phone'):
            return bad
        result = front.start_front(channel=channel)
        phone.ensure()
    elif body:
        return bad
    elif action == 'call':
        generation = bridge.begin_call()
        pane = front.find_front_pane()
        if not pane or pane.get('channel','phone') != 'phone':
            return 409, dict(ok=False, error='请先开启语音助手')
        result = bridge.dial(generation)
    else:
        result = {'stop':front.stop_front, 'hangup':bridge.hangup}[action]()
    return (200 if result['ok'] else 502), result


@operation
def post(handler, path, body):
    global _talking
    page = handler.headers.get('X-Voice-Page')
    _holder(page)                            # 在说、在要声音，就是还在用
    if path == '/voice/talk' and isinstance(body, dict) and body.pop('heard', None):
        body['page'] = page                  # 听来的话要核对窗口归属，打字的不用
    if path == '/voice/heard' and isinstance(body, dict):
        body['page'] = page
    if path == '/voice/talk':
        from .mirror_voice_mini import BUILD
        built = handler.headers.get('X-Voice-Build')
        if built != BUILD and (built or (page or '').startswith('float_')):      # 改了却没生效，先看这一条
            log('这句来自还跑着旧脚本的页面'+('（悬浮小球）' if (page or '').startswith('float_') else ''), 0)
    locked = _locked(handler)
    if path == '/voice/confirm' and locked:
        return _reply(handler, 409, dict(ok=False, error='先不发，打开 Tower 后再确认'))
    if path == '/voice/tts' and _here(handler):      # 声音从这台电脑的喇叭出：合成时就让别的活让路，不然放音断断续续
        heavy_guard.speaking(6)
    try:
        result = _action(path.rsplit('/',1)[1], body, locked, page, here=_here(handler))
    except RuntimeError as error:
        result = 503, dict(ok=False, error=str(error))
    ack_rid = None
    if path == '/voice/tts' and heard_elsewhere(page):
        result = 409, dict(ok=False, error='另一个窗口在用语音')   # 念出来会被那边听进去
    elif path == '/voice/tts' and result[0] != 400:
        if '正在重启' in body.get('text', ''):
            ack_rid = _restarting()
        now, (talker, until) = time.monotonic(), _talking
        wait = max(0, until-now-1) if body.get('more') and talker == page else 0      # 同一段的后半截：前半截还没念完，往后接着算
        _talking = page, now+1+wait+len(body['text'])/4   # 每秒约四五个字
        if _here(handler):
            heavy_guard.speaking(2+wait+len(body['text'])/4*100/(100+body.get('pace', 0)))
    if len(result) > 2:
        out = handler.reply(*result[:3], extra=result[3:], csp=CSP_BOARD)
    else:
        out = _reply(handler, *result)
    if ack_rid:
        _ack_restarting(ack_rid)
    return out
