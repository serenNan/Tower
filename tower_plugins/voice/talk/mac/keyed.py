"""有的搜索框只认键盘，软件不在最前面字就打不进去：把它切到最前，点开搜索，打字。不回车，结果自己会列出来。"""
import time

from . import act, apps, press, screen

PAGES = {'飞书': 'search-command-bar'}      # 用户同意搜索时切到最前的软件 → 它的搜索框在哪一页里；要加别的先问他
FRONT_S, OPENS_S = 3, 3      # 等它到最前、等搜索框出来，各最多多久
QQ_APP, QQ_LOAD_S, QQ_PLAY_S = 'QQ音乐', 1.2, 0.8
TRACK = '''ObjC.import('Foundation');$.NSBundle.bundleWithPath('/System/Library/PrivateFrameworks/MediaRemote.framework/').load;
var R=$.NSClassFromString('MRNowPlayingRequest'),o={playing:false,title:'',artist:''};
try{o.playing=!!ObjC.unwrap(R.localIsPlaying);var d=R.localNowPlayingItem.nowPlayingInfo;
if(d){o.title=String(ObjC.unwrap(d.objectForKey('kMRMediaRemoteNowPlayingInfoTitle'))||'');
o.artist=String(ObjC.unwrap(d.objectForKey('kMRMediaRemoteNowPlayingInfoArtist'))||'')}}catch(e){}
JSON.stringify(o)'''


def owner(app, wait=0):
    """要搜的是不是这样的软件；app 空着就看眼前这个窗口是谁的。"""
    name = app.name if app else screen.window(None, wait).name
    return apps.find(name, loose=False) if name in PAGES or name == QQ_APP else None


def _until(seconds, look):
    until = time.monotonic()+seconds
    while True:
        got = look()
        if got or time.monotonic() > until:
            return got
        time.sleep(.15)


def _in_front(app):
    now = act._look('看不清'+app.name+'在不在最前面')
    return now['front'] == act._pid(app, now)


def _box(app):
    """（窗口, 搜索框）。认的是那一页的名字：聊天框、文档也是一样的框，打错地方就成了草稿。"""
    where = screen.window(app)
    rows = screen._read(where)[0]
    boxes = [screen._spot(one) for one in rows if one.get('role') in screen.FIELDS]
    ours = any(one.get('role') == 'AXWebArea' and one.get('label') == PAGES[app.name] for one in rows)
    return (where, boxes[0]) if ours and len(boxes) == 1 else None


def _said(raw):
    """框空着时里面也有个看不见的占位字。"""
    return ' '.join(raw.replace('\u200b', '').split())


def _open(app, still):
    openers = lambda view: [one for one in view.presses if screen.SEARCH.match(one.name) and not press._risky(one.name)]
    where = screen.window(app)
    found = openers(screen.look(where, openers))
    if not found:
        raise act.Failed(app.name+'里没看到搜索')
    press._go(still)
    press._click(where, found[0])
    return _until(OPENS_S, lambda: _box(app))


def _now_playing():
    try:
        return act._json(act._script(TRACK, sorry=''), '')
    except act.Failed:
        return {}


def _qq_point(shot, lx, ly):
    bounds = shot.get('window_bounds') or {}
    bw, bh = bounds.get('width', 0), bounds.get('height', 0)
    sw, sh = shot.get('screenshot_width', 0), shot.get('screenshot_height', 0)
    if bw < 500 or bh < 450 or not sw or not sh:
        raise act.Failed('QQ音乐窗口太小，没搜成')
    return round(lx/bw*sw), round(ly/bh*sh)


def _qq_play(app, where, shot, before, still):
    """搜索结果加载后尝试双击第一首歌，用系统播放状态核对是否切歌成功；失败只降级为已搜索。"""
    old = (before.get('title', ''), before.get('artist', ''))
    for lx, ly in ((400, 400), (400, 280)):
        try:
            if not still() or not _in_front(app):
                return ''
            px, py = _qq_point(shot, lx, ly)
            act.tool('double_click', '没点成播放', 6, pid=where.pid, window_id=where.id, x=px, y=py, session=screen.SESSION, post_action_wait='none')
        except act.Failed:
            return ''
        time.sleep(QQ_PLAY_S)
        now = _now_playing()
        cur = (now.get('title', ''), now.get('artist', ''))
        if now.get('playing') and cur[0] and (cur != old or not before.get('playing')):
            return cur[0]
    return ''


def _search_qqmusic(app, text, still, wait=0):
    press._go(still)
    before = act._look('看不清'+app.name+'在不在最前面')
    prior = before['front'] if before['front'] != act._pid(app, before) else None
    act.open_app(app)
    try:
        where = screen.window(app, max(wait, FRONT_S))
        if not _until(FRONT_S, lambda: _in_front(app)):
            raise act.Failed(app.name+'没切到最前，没搜成')
        shot = act.tool('get_window_state', '看不清'+app.name+'窗口', 6, pid=where.pid, window_id=where.id, include_screenshot=True, include_accessibility_tree=False, session=screen.SESSION)
        sx, sy = _qq_point(shot, 360, 46)
        press._go(still)
        act.tool('click', '搜索框没点开', 6, pid=where.pid, window_id=where.id, x=sx, y=sy, session=screen.SESSION, post_action_wait='none')
        act.tool('hotkey', '搜索框没填上', 6, pid=where.pid, window_id=where.id, keys=['cmd', 'a'], session=screen.SESSION, post_action_wait='none')
        if not _in_front(app):
            raise act.Failed('你切到别处了，没接着搜')
        got = act.tool('type_text', '搜索框没填上', 6, pid=where.pid, window_id=where.id, x=sx, y=sy, text=text, session=screen.SESSION, post_action_wait='none')
        if got.get('effect') != 'confirmed':
            raise act.Failed(app.name+'搜索框没填上')
        old_track = _now_playing()
        act.tool('press_key', '填好了，没搜成', 6, pid=where.pid, window_id=where.id, key='return', session=screen.SESSION, post_action_wait='none')
        time.sleep(QQ_LOAD_S)
        played = _qq_play(app, where, shot, old_track, still)
        said = f'在{app.name}里搜了{press.brief.shorten(text, 20)}'
        return f'{said}，正在播放{press.brief.shorten(played, 20)}' if played else said
    finally:
        if prior:
            try:
                if _in_front(app):
                    act.focus(prior)
            except act.Failed:
                pass


def search(app, text, still, wait=0):
    if app.name == QQ_APP:
        return _search_qqmusic(app, text, still, wait)
    press._go(still)
    before = act._look('看不清'+app.name+'在不在最前面')
    prior = before['front'] if before['front'] != act._pid(app, before) else None
    act.open_app(app)
    try:
        screen.window(app, max(wait, FRONT_S))
        if not _until(FRONT_S, lambda: _in_front(app)):
            raise act.Failed(app.name+'没切到最前，没搜成')
        got = _box(app) or _open(app, still)
        if not got:
            raise act.Failed(app.name+'的搜索没打开')
        where, box = got
        press._go(still)
        if _said(box.raw):                      # 上回搜的还在：选中了再打，正好换掉
            act.tool('hotkey', '搜索框没填上', 6, pid=where.pid, window_id=where.id, session=screen.SESSION, keys=['cmd', 'a'], post_action_wait='none')
        if not _in_front(app):                  # 他这会儿切走了，字会打到别处
            raise act.Failed('你切到别处了，没接着搜')
        press._do('type_text', where, box, '搜索框没填上', text=text)
        if not _until(press.WROTE_S, lambda: (now := _box(app)) and _said(now[1].raw) == _said(text)):
            raise act.Failed('搜索框没填对，看一眼')
        return f'在{app.name}里搜了{press.brief.shorten(text, 20)}'
    finally:
        if prior:                               # 原本不是飞书在最前，搜完切回他刚才用的窗口；切回失败不盖掉原结果
            try:
                if _in_front(app):
                    act.focus(prior)
            except act.Failed:
                pass
