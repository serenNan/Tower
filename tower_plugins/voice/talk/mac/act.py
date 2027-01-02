"""替用户动电脑：只用系统自带的命令和已装的摆窗口工具，不碰鼠标键盘。办不成抛 Failed，写明怎么说。"""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .. import log, voice_brief as brief
from . import apps, orders

# 屏幕、最前面的软件、开着的软件；左下角起算
LOOK = '''ObjC.import('AppKit');var w=$.NSWorkspace.sharedWorkspace,s=$.NSScreen.screens,a=w.runningApplications,o=[],r=[];
for(var i=0;i<s.count;i++){var f=s.objectAtIndex(i).frame,v=s.objectAtIndex(i).visibleFrame;o.push([f.origin.x,f.origin.y,f.size.width,f.size.height,v.origin.x,v.origin.y,v.size.width,v.size.height])}
for(i=0;i<a.count;i++){var p=a.objectAtIndex(i);if(p.activationPolicy==0)r.push([p.processIdentifier,ObjC.unwrap(p.bundleURL.path)||''])}
JSON.stringify({screens:o,front:w.frontmostApplication.processIdentifier,web:ObjC.unwrap(w.URLForApplicationToOpenURL($.NSURL.URLWithString('https://example.com')).path)||'',running:r})'''
# 收起那一下自己报的成败不准，隔一会儿看它藏没藏
HIDE = '''function run(a){ObjC.import('AppKit');var one=()=>$.NSRunningApplication.runningApplicationWithProcessIdentifier(parseInt(a[0]));one().hide;
for(var i=0;i<8&&!one().hidden;i++)$.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(.1));return String(one().hidden)}'''
# 把刚才在用的软件切回最前（比如飞书搜完之后）
FRONT = '''function run(a){ObjC.import('AppKit');var one=$.NSRunningApplication.runningApplicationWithProcessIdentifier(parseInt(a[0]));
return one?String(one.activateWithOptions(2)):'false'}'''
# 进程在跑却没可见窗口（隐藏/上次关了主窗）时，按点程序坞的方式拉出主窗口
REOPEN = '''function run(a){ObjC.import('AppKit');var one=$.NSRunningApplication.runningApplicationWithProcessIdentifier(parseInt(a[0]));if(one&&one.hidden)one.unhide;
Application(a[1]).reopen();return 'ok'}'''
# 正在播放的归系统管，谁占着就发给谁，不能指定软件；Tower 自己念话也会占着，那就不发
MEDIA = '''function run(a){ObjC.import('Foundation');$.NSBundle.bundleWithPath('/System/Library/PrivateFrameworks/MediaRemote.framework/').load;
ObjC.bindFunction('MRMediaRemoteSendCommand',['bool',['int','id']]);var R=$.NSClassFromString('MRNowPlayingRequest'),c=null,o={who:'',was:false,now:false,ours:false};
function wait(s){$.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(s))}
function on(){return !!ObjC.unwrap(R.localIsPlaying)}
function song(){try{var d=R.localNowPlayingItem.nowPlayingInfo;return ['Title','Artist','Duration'].map(k=>String(ObjC.unwrap(d.objectForKey('kMRMediaRemoteNowPlayingInfo'+k)))).join('|')}catch(e){return ''}}
try{c=R.localNowPlayingPlayerPath.client;o.who=ObjC.unwrap(c.valueForKey('parentApplicationBundleIdentifier'))||ObjC.unwrap(c.valueForKey('bundleIdentifier'))||''}catch(e){}
if(!o.who)return JSON.stringify(o);
o.was=o.now=on();o.ours=o.who==='com.serennan.towermirror';
if(o.ours||(a[0]==='pause'&&!o.was)||(a[0]==='play'&&o.was))return JSON.stringify(o);
var s=song();$.MRMediaRemoteSendCommand({play:0,pause:1,next:4,prev:5}[a[0]],$());
for(var i=0;i<14;i++){wait(.15);o.now=on();o.changed=song()!==s;if(i&&(a[0]==='pause'?!o.now:a[0]==='play'?o.now:o.changed))break}
return JSON.stringify(o)}'''
VOLUME = '''on run argv
set way to item 1 of argv
set v to output volume of (get volume settings)
if v is missing value then return "none"
if way is "off" then
set volume with output muted
else if way is "on" then
set volume without output muted
else
if way is "+" then
set v to v + 15
else if way is "-" then
set v to v - 15
else
set v to way as integer
end if
if v > 100 then set v to 100
if v < 0 then set v to 0
set volume without output muted
set volume output volume v
end if
delay 0.1
set s to (get volume settings)
if output muted of s then return "off"
return (output volume of s) as text
end run'''
SAFE = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.csv', '.ppt', '.pptx', '.txt', '.md', '.rtf', '.pages', '.numbers', '.key', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.mp3', '.m4a', '.wav', '.mp4', '.mov', '.html', '.eml'}
OPEN_S = 6
SAYS = dict(left='放左边', right='放右边', top='放上半边', bottom='放下半边', full='铺满', center='居中', bigger='放大', smaller='缩小')


class Failed(Exception):
    pass


def run(name, *args, sorry, timeout=6, slow=None):
    """跑一条命令，返回它说的；没成就记下原因，念 sorry，一直没回话念 slow。日志不写参数，里面有用户的文件名。"""
    program = shutil.which(name) or str(Path.home()/'.local/bin'/name)
    try:
        proc = subprocess.run([program, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        log(f'动电脑 {name} {type(error).__name__}', -1)
        raise Failed(slow if slow and isinstance(error, subprocess.TimeoutExpired) else sorry) from error
    log(f'动电脑 {name}'+(' '+' '.join(proc.stderr.split())[:200] if proc.returncode else ''), proc.returncode)
    if proc.returncode:
        raise Failed(sorry)
    return proc.stdout.strip()


def _json(out, sorry):
    try:
        got = json.loads(out)
    except ValueError:
        got = None
    if not isinstance(got, dict):
        log('动电脑 回话看不懂', -1)
        raise Failed(sorry)
    return got


def _script(script, *args, sorry):
    return run('osascript', '-l', 'JavaScript', '-e', script, *args, sorry=sorry)


def _look(sorry):
    return _json(_script(LOOK, sorry=sorry), sorry)


def _pid(app, now):
    """这个软件现在的进程；没开着返回 None。"""
    want = app.path or now.get('web')
    return next((pid for pid, path in now['running'] if path and want and os.path.realpath(path) == os.path.realpath(want)), None)      # Safari 在「应用程序」里只是个链接


def open_app(app):
    run('open', app.path, sorry=app.name+'没打开', timeout=OPEN_S, slow=app.name+'还在打开，等一下')
    return '打开'+app.name


def focus(pid):
    """把指定软件切回最前，失败不抛错。"""
    try:
        return _script(FRONT, str(pid), sorry='') == 'true'
    except Failed:
        return False


def open_site(url, name):
    run('open', url, sorry=name+'没打开', timeout=OPEN_S, slow=name+'还在打开，等一下')
    return '打开'+name


def _frame(where, x, y, width, height, at):
    """可用区里占哪一块；at 是窗口现在的位置大小，放大缩小、居中照它算。"""
    half = dict(left=(x, y, width/2, height), right=(x+width/2, y, width/2, height), top=(x, y, width, height/2), bottom=(x, y+height/2, width, height/2), full=(x, y, width, height))
    if where in half:
        return half[where]
    size = dict(bigger=1.2, smaller=0.8).get(where, 1)
    wide, tall = min(width, at['width']*size), min(height, at['height']*size)
    if where == 'center':
        return x+(width-wide)/2, y+(height-tall)/2, wide, tall
    left, top = at['x']+(at['width']-wide)/2, at['y']+(at['height']-tall)/2       # 原地变大变小，不出屏幕
    return max(x, min(left, x+width-wide)), max(y, min(top, y+height-tall)), wide, tall


def _shared(one, two):
    """两块重叠了多大。"""
    wide = min(one[0]+one[2], two[0]+two[2])-max(one[0], two[0])
    tall = min(one[1]+one[3], two[1]+two[3])-max(one[1], two[1])
    return max(0, wide)*max(0, tall)


def _box(window):
    return tuple(window['bounds'][key] for key in ('x', 'y', 'width', 'height'))


def tool(name, sorry, timeout=6, **ask):
    got = _json(run('cua-driver', 'call', name, json.dumps(ask), sorry=sorry, timeout=timeout), sorry)
    if got.get('effect') == 'refused' or got.get('ok') is False or got.get('isError'):
        log('动电脑 驱动拒绝 '+name, -1)
        raise Failed(sorry)
    return got


def _windows(sorry, **filters):
    got = tool('list_windows', sorry, **filters).get('windows')
    if not isinstance(got, list):
        log('动电脑 没说有哪些窗口', -1)
        raise Failed(sorry)
    return got


def _put(window, frame, whose):
    """把窗口摆过去；返回要补的一句。有的软件不让改大小，工具会干等四秒：到点就自己看摆成什么样了。"""
    ask = dict(pid=window['pid'], window_id=window['window_id'], **dict(zip(('x', 'y', 'width', 'height'), frame)))
    try:
        if tool('set_window_frame', '', timeout=1.5, **ask).get('effect') == 'confirmed':
            return ''
    except Failed:
        pass
    for _ in range(4):      # 前一个窗口不肯动时，工具还在等它，这个得排一会儿
        now = next((_box(one) for one in _windows(whose+'不知道动没动') if one['window_id'] == window['window_id']), _box(window))
        if now != _box(window):
            break
        time.sleep(.7)
    both = _shared(now, frame)
    if both > .7*(now[2]*now[3]+frame[2]*frame[3]-both):
        return ''
    if now == _box(window):
        raise Failed(whose+'不让动')
    if not (frame[0] <= now[0]+now[2]/2 <= frame[0]+frame[2] and frame[1] <= now[1]+now[3]/2 <= frame[1]+frame[3]):
        raise Failed(whose+'动了，没到位')
    return '，大小它不让改'


def _reopen(pid, path):
    """进程在跑却没可见窗口时拉出主窗口；不支持或失败时不阻断。"""
    try:
        run('osascript', '-l', 'JavaScript', '-e', REOPEN, str(pid), path, sorry='', timeout=2)
    except Failed:
        pass


def _seen(app, wait):
    """（屏幕和软件, 露着的窗口从前到后, 要摆的那个）；wait：刚打开的软件，最多等这么久它的窗口。"""
    sorry, until, now, pid, reopened = '摆窗口的工具没开，没动成', time.monotonic()+wait, None, None, False
    while True:
        if now is None or pid is None:
            now = _look(sorry)
            pid = _pid(app, now) if app else now['front']
        shown = sorted((one for one in _windows(sorry) if one['is_on_screen'] and one['layer'] == 0 and one['z_index'] is not None), key=lambda one: -one['z_index'])
        window = next((one for one in shown if one['pid'] == pid and min(_box(one)[2:]) > 150), None)
        if not now['screens']:
            raise Failed('电脑没接屏幕，摆不了窗口')
        if window:
            return now, shown, window
        path = (app.path or now.get('web')) if app else ''
        if wait and pid and path and not reopened:
            reopened = True
            _reopen(pid, path)
            time.sleep(.2)
            continue
        if time.monotonic() >= until:
            raise Failed((app.name if app else '最前面的软件')+'没开着窗口')
        time.sleep(.3)


def _area(screens, box):
    """窗口所在那块屏能用的地方。系统从左下角起算，窗口工具从左上角起算；副屏的菜单栏系统常漏报，照主屏的留。"""
    top = screens[0][3]
    bar = top-screens[0][5]-screens[0][7]
    areas = [((x, top-y-tall, wide, tall), (left, top-low-high, across, high)) for x, y, wide, tall, left, low, across, high in screens]
    full, area = max(areas, key=lambda one: _shared(one[0], box))
    lost = max(0, full[1]+bar-area[1])
    return area[0], area[1]+lost, area[2], area[3]-lost


def place(app, where, wait=0):
    now, shown, window = _seen(app, wait)
    area = _area(now['screens'], _box(window))
    frame = tuple(map(round, _frame(where, *area, window['bounds'])))
    more = _put(window, frame, app.name if app else '这个窗口')
    above = [one for one in shown if one['z_index'] > window['z_index'] and one['pid'] != window['pid']]
    covered = app and any(_shared(_box(one), frame) > frame[2]*frame[3]/2 for one in above)
    return (app.name if app else '')+SAYS[where]+'了'+more+('，被前面的窗口挡着' if covered else '')


def hide(app):
    name = app.name if app else '最前面的软件'
    now = _look(name+'没收起来')
    pid = _pid(app, now) if app else now['front']
    if not pid:
        raise Failed(name+'没开着')
    if _script(HIDE, str(pid), sorry=name+'没收起来') != 'true':
        raise Failed(name+'没收起来')
    return (app.name if app else '')+'收起来了'


def volume(to):
    got = run('osascript', '-e', VOLUME, str(to), sorry='电脑音量没调成')
    if got == 'none':
        raise Failed('现在用的音箱电脑调不了大小，要按显示器或音箱上的键')
    return '电脑静音了' if got == 'off' else '电脑音量'+got


def media(key):
    sorry = '没动成正在播放的'
    got = _json(_script(MEDIA, key, sorry=sorry), sorry)
    if got.get('ours'):
        raise Failed('现在占着播放的是 Tower，动不了别的软件')
    if key == 'pause':
        if got['now']:
            raise Failed('发了暂停，它没停')
        return '停了' if got['was'] else '现在没在放'
    if not got['who']:
        raise Failed('没有能接着放的，先打开音乐软件')
    if key == 'play' and not got['now']:
        raise Failed('发了继续，它没放')
    if key != 'play' and not got.get('changed'):
        raise Failed('发了换歌，没见它换')
    return dict(play='接着放了', next='换下一首了', prev='换上一首了')[key]


def _tries(what):
    """照原话找；没有再去掉末尾的「夹」「文件」：叫「工作文件」的，嘴上常说「工作文件夹」。返回（字, 只要文件夹）。"""
    yield what, False
    for tail in ('夹', '文件夹') if what.endswith('文件夹') else ('文件', '文档'):
        if what.endswith(tail) and len(what)-len(tail) > 1:
            yield what.removesuffix(tail), what.endswith('文件夹')


def changed(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0


def find(what, folder):
    """名字里带这几个字的文件和文件夹；返回（找了哪, 路径, 有几个名字一字不差, 是不是只会指头一个）。一字不差的在前，再按最近改过的排。"""
    places = [folder] if folder else list(orders.FOLDERS)
    for said, only in _tries(what):
        paths = _named(said, only, places)
        if paths:
            break
    same = {path: apps.plain(said) in (apps.plain(Path(path).stem), apps.plain(Path(path).name)) for path in paths}
    exact = sum(same.values())
    return (dict(Desktop='桌面上', Downloads='下载里', Documents='文稿里').get(folder, '桌面、下载、文稿里都'),
            sorted(paths, key=lambda path: (same[path], changed(path)), reverse=True), exact, exact == 1 or len(paths) == 1 and said == what)


def _named(said, only, places):
    words = [word for word in re.split(r'的|\s+', ''.join(char for char in said if char.isalnum() or char in ' _.-')) if word]      # 「乙方的报价」：两截都在名字里就算
    if not words:
        raise Failed('没听清找什么文件')
    ask = ' && '.join([f'kMDItemFSName == "*{word}*"cd' for word in words]+['kMDItemContentType == "public.folder"']*only)
    out = run('mdfind', *(part for place in places for part in ('-onlyin', str(Path.home()/place))), ask, sorry='现在找不了文件', timeout=4,
              slow='电脑上弹了个框，问让不让看这个文件夹，点了允许再说一遍')      # 头一回找，系统要用户点头，不点就一直等着
    for place in () if out else places:              # 用户点过不允许：系统不报错，只当没有
        try:
            os.listdir(Path.home()/place)
        except PermissionError as error:
            log('动电脑 看不了 '+place, -1)
            raise Failed(f'系统没让看{orders.FOLDERS[place]}，要在系统设置的「文件与文件夹」里给 Python 打开') from error
        except FileNotFoundError:
            continue
    return [path for path in out.splitlines() if not os.path.basename(path).startswith(('~$', '.'))]


def called(path):
    return brief.shorten(Path(path).name if os.path.isdir(path) else Path(path).stem, 20)


def _harmless(path):
    """文档、图片、普通文件夹。先认出真身：快捷方式可以起名叫「说明.pdf」，指的却是程序。"""
    real = os.path.realpath(path)
    kind = run('mdls', '-raw', '-name', 'kMDItemContentType', real, sorry='没看清那是什么文件')
    return kind == 'public.folder' if os.path.isdir(real) and Path(real).suffix.lower() not in SAFE else Path(real).suffix.lower() in SAFE and kind != 'com.apple.alias-file'


def open_file(path):
    if not _harmless(path):
        raise Failed('这是程序或不认识的文件，不替你打开')
    run('open', path, sorry=called(path)+'没打开', timeout=OPEN_S, slow=called(path)+'还在打开，等一下')
    return '打开'+called(path)
