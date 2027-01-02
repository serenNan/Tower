"""替他打开手机上的一个软件：和看手机屏幕走同一条路，手机真锁着时系统自己会拒绝。"""
import json
import tempfile
import time
from pathlib import Path

from tower_app import local_config

from . import log, voice_judge as judge
from .voice_phone_screen import LEFT, Failed, _device

MOST_S = 20


def _apps(phone, folder, until):
    """手机上装了哪些：{显示名: [编号]}，同名的都留着。"""
    path = folder/'apps.json'
    _device('列软件', until, 'info', 'apps', '--include-all-apps', '--device', phone, '-j', str(path))
    found = {}
    try:
        for one in json.loads(path.read_text(encoding='utf-8'))['result']['apps']:
            if one.get('name') and one.get('bundleIdentifier'):
                found.setdefault(' '.join(one['name'].split()), []).append(one['bundleIdentifier'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        log('看手机 软件名单读不懂', -1)
        raise Failed('没读到手机上装了哪些软件') from None
    return found


def _pick(want, names):
    """他说的是哪一个：一字不差直接认，否则照 rules/phone-app.md 让快模型从名单里挑。都不是返回空串，没答上来返回 None。"""
    plain = lambda text: ''.join(text.split()).casefold()
    same = [name for name in names if plain(name) == plain(want)]
    if len(same) == 1:
        return same[0]

    def read(line):
        line = line.strip().strip('「」。')
        return '' if line == '都不是' else line if line in names else None
    return judge.quick('开手机哪个软件', judge.rule('phone-app'), f'他说：{" ".join(want.split())[:60]}\n手机上有：{"、".join(names)}', read)


def launch(want):
    phone = (local_config.get('TOWER_VOICE_PHONE') or '').strip()
    if not phone:
        return dict(ok=False, spoken='还没设好是哪台手机')
    if not want.strip():
        return dict(ok=False, spoken='要打开手机上的哪个软件？')
    until = time.monotonic()+MOST_S
    try:
        with tempfile.TemporaryDirectory(prefix=LEFT) as folder:
            apps = _apps(phone, Path(folder), until)
        name = _pick(want, list(apps))
        if not name:
            raise Failed('没听准是手机上的哪个软件，再说一遍名字' if name is None else f'手机上没找到{want.strip()[:20]}')
        if len(apps[name]) > 1:
            raise Failed(f'手机上有{len(apps[name])}个都叫{name}，分不清是哪个，没开')
        _device('开软件', until, 'process', 'launch', '--device', phone, apps[name][0], once='没打开成，在手机上看一眼')
    except Failed as error:
        return dict(ok=False, spoken=str(error))
    return dict(ok=True, 软件=name, spoken=f'手机上打开{want.strip()[:20]}了')
