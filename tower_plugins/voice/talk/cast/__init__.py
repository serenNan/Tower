"""声音名册：一个声音一份 .md，文件名是代号（Windows 念的，和那头成品目录里的文件夹同名）。
开头几行「键: 值」，空一行，后面整段是人设，没写就是没有人设：
  name 叫什么；heard 听写常把名字听成哪些字，空格隔开；about 设置里写的一句它是谁；hello 试听时说的话；by 谁来念（WHERE 里的一种）；edge 在线合成用哪个声音，Windows 念不了时也由它顶上；order 同一组里排第几。
加一个声音就加一份文件，重启后处处能用；改人设马上生效。
用户在语音设置里改过的人设另存在本机 voice-cast 里，只有正文，有它就用它；这里的是自带的那份，不动。"""
import os
from pathlib import Path

from tower_app.features.web.core import safe_save

from .. import ROOT, log

FOLDER = Path(__file__).parent
LIMIT = 1000      # 人设最多几个字，太长会拖慢换人后的头一句
WHERE = dict(windows='自己练的 · Windows 念', edge='在线', mac='本机')      # 设置里也按这个顺序分组


def _read(path):
    head, _, body = path.read_text(encoding='utf-8').partition('\n\n')
    return dict(line.split(': ', 1) for line in head.splitlines()), body.strip()


def _load(folder=FOLDER):
    """哪份写坏了就少那一个声音，记下是哪份；各个页面都要用名册，不能因为一份文件全打不开。"""
    found = []
    for path in sorted(folder.glob('*.md')):
        try:
            head = _read(path)[0]
            if missing := {'name', 'about', 'hello', *(['edge'] if head['by'] != 'mac' else [])}-set(head):
                raise KeyError(*sorted(missing))
            found.append(([*WHERE].index(head['by']), int(head['order']), path.stem, head))
        except (OSError, ValueError, KeyError) as error:
            log(f'声音名册 {path.name} 写坏了，先不用它 {type(error).__name__} {error}', -1)
    return {voice: head for _, _, voice, head in sorted(found, key=lambda one: one[:3])}


CAST = _load()


def _mine(voice):
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')/'voice-cast'/f'{voice}.md'


def persona(voice):
    """现在用的人设：用户改过就用他的（清空了就是空的），没改过或那份读不了就用自带的。"""
    if voice not in CAST:
        return ''
    try:
        return _mine(voice).read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        log(f'改过的人设 {voice}.md 读不了，先用自带的 {type(error).__name__}', -1)
    return plain(voice)


def styles():
    """给设置页：每个声音现在用的和自带的人设。"""
    return [dict(voice=voice, name=head['name'], text=persona(voice), plain=plain(voice)) for voice, head in CAST.items()]


def restyle(voice, text):
    """存下用户改的人设，返回存成什么样；和自带的一样就不另存，以后自带的改好了能跟上。写不进去照抛。"""
    text = '\n'.join(text.splitlines()).strip()
    if text == plain(voice):
        _mine(voice).unlink(missing_ok=True)
    else:
        safe_save.write(_mine(voice), text)
    log(f'改人设 {voice} {len(text)} 字', 0)
    return text


def plain(voice):
    """自带的人设正文；没有这个声音、没写人设、文件正好坏了，都是空的。"""
    try:
        return _read(FOLDER/f'{voice}.md')[1] if voice in CAST else ''
    except (OSError, ValueError) as error:
        log(f'人设 {voice}.md 读不了 {type(error).__name__}', -1)
        return ''


def called():
    """每个声音叫什么：听写和改错字照着认，加了新声音自动带上。叠字的（晓晓）和「小小」这类平常话分不开，不带。"""
    return [head['name'] for head in CAST.values() if len(set(head['name'])) > 1]


def by(where):
    return tuple(voice for voice, head in CAST.items() if head['by'] == where)
