"""电话通道：后台线程负责等来电、收听和播报，前台只回答文字。"""
import re
import threading
import time

from tower_app.features.web.core import mirror_preview

from . import log, operation
from . import voice_bridge as bridge
from . import voice_diary as diary
from . import voice_direct as direct
from . import voice_dispatch as dispatch
from . import voice_front_ctl as front
from . import voice_web_audio as audio

RETRY_S = 10       # 电话桥离线或窗口查询失败后多久再试
POLL_S = 0.7
ANSWER_S = 180     # 单次提问最多等多久
MAX_ERRORS = 3
UNHEARD_S = 3       # 这么快就断线，结果不可能念完
GREETING = '你好，请讲'
_lock = threading.Lock()
_thread = None
_online = False
_off = False       # 插件关掉了


def _wanted():
    return not _off and front.recorded_channel() == 'phone'


def ensure():
    """电话前台在运行时保证有且只有一个接听线程；预览副本不抢线上来电。"""
    global _thread, _off
    with _lock:
        _off = False
        if _thread or not _wanted() or not mirror_preview.starts_background_workers():
            return
        _thread = threading.Thread(target=_run, daemon=True, name='voice-phone')
        _thread.start()


def stop():
    global _off
    _off = True


def listening():
    return _thread is not None and _online


def _finished(force=False):
    global _thread, _online
    with _lock:
        if _wanted() and not force:
            return False
        _thread, _online = None, False
        return True


def _run():
    global _online
    while not _finished():
        try:
            if not front.find_front_pane():
                _finished(force=True)      # 前台已退出：不空转，重开前台时会再起
                return
            _online = bridge.online()
            result = bridge.wait(_wanted) if _online else {}
            _online = _online and result.get('ok', True)
            if result.get('connected') or result.get('incoming'):
                _talk()
            elif not _online:
                time.sleep(RETRY_S)
        except Exception as error:  # 接听线程不能因一次异常就没人接电话；记类型后重试
            log('接听异常 '+type(error).__name__, -1)
            _online = False
            time.sleep(RETRY_S)


def _switched():
    """用户挂断又重拨了没有；换了或查不清都作废旧指令，宁可让用户重说一遍。"""
    changed = bridge.new_call()
    if changed is not False:
        dispatch.pending.clear()
    if changed:
        log('换了一通新电话', 0)
    return changed


@operation
def _talk():
    log('电话接通', 0)
    dispatch.pending.clear()
    say, news, errors = GREETING, None, 0      # news：领来要念的结果，没念成要还
    try:
        while _wanted():
            if not say and not news and not errors:
                news = _news()
            began = time.monotonic()
            heard = bridge.converse(say or (news['text'] if news else ''))
            unheard = not heard['ok'] or heard.get('ended') and time.monotonic()-began < UNHEARD_S
            if news and not unheard:
                diary.add('news', news['text'])
            say, news = '', _give_back(news) if unheard else None
            if heard.get('ended'):
                break
            if heard.get('user'):
                _switched()                # 收听时就换了：这句是新电话说的，先作废旧指令再处理
                diary.add('me', heard['user'].strip(), via='电话', cut=True if heard.get('unplayed') else None)
                news = _asked(heard)               # 问来的结果念出去时再记
                say = '' if news else _answer(heard)
                if not news:
                    diary.add('bot', say, ignored=None if say else True)
            errors = 0 if heard['ok'] else errors+1
            if not errors and not heard.get('user'):
                continue
            changed = _switched()
            if changed:
                say, news, errors = GREETING, _give_back(news), 0      # 旧回答不带进新电话
            elif errors >= MAX_ERRORS and changed is False:
                bridge.release()
                break
            elif errors:                   # 查不清是不是新电话时不挂断，等电话桥恢复
                time.sleep(RETRY_S if changed is None else min(RETRY_S, 1))
    finally:
        _give_back(news)
        dispatch.pending.clear()
        log('电话结束', -1 if errors else 0)


def _give_back(news):
    if news:
        dispatch.follow.back(news['ids'])


def _asked(heard):
    """用户问派出去的活做完没有：直接念结果；有待确认的、上一句没播完的走原来的路。"""
    try:
        return None if heard.get('unplayed') or dispatch.pending.current() else dispatch.asked(heard['user'])
    except RuntimeError as error:
        log('结果查询失败 '+type(error).__name__, -1)
        return None


def _news():
    """没有话要回时，插播派出去的会话的结果；用户选了「问了才念」就不插播。"""
    if dispatch.follow.hushed():
        return None
    try:
        item = dispatch.news()
        return item if item and dispatch.follow.take(item['ids']) else None
    except RuntimeError as error:
        log('结果播报失败 '+type(error).__name__, -1)
        return None


def _answer(heard):
    text = dispatch.fix_names(heard['user'].strip())
    try:
        cut = bool(heard.get('unplayed'))
        decided = dispatch.decide(text, cut=cut, hush=bool(cut and direct.HUSH.fullmatch(text)))
        if decided:
            return decided
        sent = text
        if heard.get('unplayed'):
            sent += f'（你上一句没播完的是：{heard["unplayed"]}，请一并简短补上）'
        sent = dispatch.compose(sent)
        dispatch.hear(text, sent)
        return _ask(sent)
    except RuntimeError as error:
        log('回答失败 '+type(error).__name__, -1)
        return str(error)


def _ask(text):
    with front.LOCK:
        pane = front.find_front_pane()
        if not pane:
            return '语音前台已退出，请在 Tower 重新开启'
        before = audio.latest_reply(pane).get('last_id')
        code, message = dispatch._send(dict(pane, id=pane['pane_id'], sid=front.sid(pane)), text, pane)
    if not 200 <= code < 300:
        return '没有发出去：'+str(message)
    deadline = time.monotonic()+ANSWER_S
    while time.monotonic() < deadline and _wanted():
        time.sleep(POLL_S)
        pane = front.find_front_pane()
        if not pane:
            return '语音前台已退出，请在 Tower 重新开启'
        reply = audio.latest_reply(pane, after=before, prompt=text)
        if reply.get('turn') is not None and not reply.get('busy'):
            item = dispatch.pending.current()
            say = item['prompt'] if item else reply['spoken']
            if item:
                dispatch.pending.told(item)
            return say if re.search(r'\w', say) else ''        # 只回标点：没当成对它说的话，接着听
    return '这个还没答完，请稍后再问一次'
