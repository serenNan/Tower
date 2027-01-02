"""对着手机说，让电脑翻页：看得见的电脑页面来对时时报一声自己在；要翻的网址记给最近用着的那一页，它下次来问就带走。只在内存里，服务重启就算了。"""
import threading
import time

from tower_plugins.voice.talk import log

SEEN_S = 8       # 电脑页面每 5 秒来一次，这么久没来就当它没了；关掉、被挡住会自己说一声
KEEP_S = 10      # 要翻的页过了这么久没人来取就不算了，免得过后突然翻走
AWAY = '电脑上的 Tower 没在屏幕上，翻不了'
_lock = threading.Lock()
_desks = {}      # 电脑页面 -> （上次来的时间, 上次用着它的时间）
_order = None    # （哪一页, 网址, 到几时）


def seen(page, ago):
    """电脑页面来报到；ago：它多少秒前正用着，None 是走了、被挡住了。"""
    now = time.monotonic()
    with _lock:
        for old in [key for key, (last, _) in _desks.items() if now-last > SEEN_S]:
            del _desks[old]
        if ago is None:
            _desks.pop(page, None)
        else:
            _desks[page] = now, now-ago


def is_desk(page):
    """就在电脑上：来报到过的页面，或悬浮在外面的那颗小球（它自己不翻页，不用报到）。"""
    return page in _desks or str(page).startswith('float_')


def near(holder):
    """有没有别的设备正开着语音：有才值得每秒来问一次。"""
    return bool(holder) and not is_desk(holder)


def take(page):
    """这一页要翻到哪；没有返回 None。取一次就没了。"""
    global _order
    with _lock:
        order = _order
        if not order or order[0] != page:
            return None
        _order = None
    return order[1] if time.monotonic() < order[2] else None


def send(url):
    """让电脑上最近用着的那一页翻过去；没有看得见的页面返回 False。"""
    global _order
    now = time.monotonic()
    with _lock:
        live = [(used, last, page) for page, (last, used) in _desks.items() if now-last <= SEEN_S]
        if live:
            _order = max(live)[2], url, now+KEEP_S
    log('电脑翻页 '+url, 0 if live else -1)
    return bool(live)


def place(done, page):
    """要打开的页面，他说了要在电脑上开的就在电脑上开，说话的这台不翻；本来就对着电脑说的，照常翻这一页。"""
    done = dict(done)
    if not done.pop('far', None) or 'open' not in done or not page or is_desk(page):
        return done
    return dict(done, spoken='电脑上'+done['spoken']) if send(done.pop('open')) else dict(done, spoken=AWAY)


def settle(reply, page, ask=''):
    """前台听懂了要在电脑上开：答完时送过去，说话的这台不翻。ask：这次一起念的确认语，翻不成也得念。"""
    reply = dict(reply)
    if not reply.pop('far', None) or not page or is_desk(page) or 'open' not in reply:
        return reply
    url = reply.pop('open')
    if reply.get('busy') or reply.get('turn') is None or send(url):
        return reply
    return dict(reply, spoken=AWAY+('。'+ask if ask else ''))
