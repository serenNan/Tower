"""这台电脑装了哪些软件，用户嘴里的名字指哪一个。"""
import re
import subprocess
import time
from pathlib import Path
from typing import NamedTuple

from .. import log, voice_names as names

ALSO = {'Google Chrome': ('谷歌浏览器', '谷歌', 'Chrome', '浏览器'), 'Visual Studio Code': ('VS Code', '代码编辑器'), 'Safari': ('Safari', '苹果浏览器'), '哔哩哔哩': ('B站',), 'wpsoffice': ('WPS',),
        'System Settings': ('电脑设置',), 'Microsoft Word': ('Word',), 'Microsoft Excel': ('Excel',), 'Microsoft PowerPoint': ('PPT', 'PowerPoint'), 'Microsoft Outlook': ('Outlook',),
        'Microsoft Edge': ('Edge',), 'Telegram': ('TG', '电报'), 'AweSun': ('向日葵',), 'TickTick': ('滴答',), 'Notes': ('苹果备忘录',), 'TencentMeeting': ('会议软件',)}
FOLDERS = '/Applications', '/System/Applications', str(Path.home()/'Applications'), '/System/Library/CoreServices'      # 只看这几处：全盘找会碰到桌面，后台服务没得到允许就一直卡着
PLACE = re.compile(rf'(?:/System)?/Applications/(?:Utilities/)?[^/]+\.app|{re.escape(str(Path.home()))}/Applications/[^/]+\.app|/System/Library/CoreServices/Finder\.app')
KEEP_S, OPEN_S = 300, 5
_known = 0, []      # 上次看的时间、那时装着的
_open = -OPEN_S, []  # 上次看的时间、那时开着的
RUNNING = '''ObjC.import('AppKit');var r=$.NSWorkspace.sharedWorkspace.runningApplications,o=[];for(var i=0;i<r.count;i++){var a=r.objectAtIndex(i);if(a.activationPolicy==0&&a.bundleURL.path)o.push(ObjC.unwrap(a.bundleURL.path))}o.join('|')'''


class App(NamedTuple):
    name: str
    path: str


def key(name):
    return ''.join(part[0] for part in names._tokens(name))


BROWSER = App('浏览器', '')      # 刚打开网站的那个，动手时才问系统是哪一个


def plain(name):
    return re.sub(r'[\W_]', '', name).casefold()


def installed():
    """[(软件, 它的各种叫法)]；看不成返回上次的。"""
    global _known
    if time.monotonic()-_known[0] < KEEP_S and _known[1]:
        return _known[1]
    try:
        proc = subprocess.run(['mdfind', *(part for folder in FOLDERS for part in ('-onlyin', folder)), 'kMDItemContentType == "com.apple.application-bundle"', '-attr', 'kMDItemDisplayName'], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        log('看装了哪些软件 '+type(error).__name__, -1)
        return _known[1]
    found = []
    for line in proc.stdout.splitlines():
        path, _, shown = line.partition('   kMDItemDisplayName = ')
        if PLACE.fullmatch(path):
            stem = Path(path).stem
            shown = shown.strip().removesuffix('.app') or stem
            found.append((App(shown, path), (shown, stem, *ALSO.get(stem, ()))))
    log(f'看装了哪些软件 {len(found)} 个', proc.returncode)
    if found:
        _known = time.monotonic(), found
    return _known[1]


def find(said, loose=True):
    """这个名字是哪个软件：先一字不差，再看读音一样；loose 时还认只有一个软件名里带这几个字的。"""
    said = said.strip()
    if not plain(said):
        return None
    rows = installed()
    same = lambda is_it: next((app for app, called in rows if any(is_it(name) for name in called)), None)
    part = [app for app, called in rows if len(plain(said)) > 1 and any(plain(said) in plain(name) for name in called)]
    return same(lambda name: plain(name) == plain(said)) or same(lambda name: key(said) and key(name) == key(said)) or (part[0] if loose and len(part) == 1 else None)


def running():
    """正开着、看得见的软件名；看不成返回空的。"""
    global _open
    if time.monotonic()-_open[0] < OPEN_S:
        return _open[1]
    try:
        proc = subprocess.run(['osascript', '-l', 'JavaScript', '-e', RUNNING], capture_output=True, text=True, timeout=2)
        paths = proc.stdout.strip().split('|') if proc.returncode == 0 else []
    except (OSError, subprocess.SubprocessError) as error:
        log('看开着哪些软件 '+type(error).__name__, -1)
        return []
    named = {app.path: app.name for app, _ in installed()}
    _open = time.monotonic(), [named[path] for path in dict.fromkeys(paths) if path in named]
    return _open[1]
