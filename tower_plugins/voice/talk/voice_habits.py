"""用户交代以后一直照办的规矩（「以后语音的事都发给那个会话，别问我」）：存在本机，前台换新、重开都带上。"""
import fcntl
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path

from tower_app.features.web.core import safe_save
from . import ROOT

LASTING = re.compile(r'(?!.*(?:吗|呢|什么|怎么样|[？?])[。！!\s]*$).*(?:以后(?!再说)|之后都|今后|往后|后续|下次|平时|凡是|只要是?|记住|记着|记一下|从现在|从今|每次|每回|老是?问|一直|一律|永远|默认|别再'
                     r'|(?:不要|不用|别).{0,4}(?:问|确认)|都(?:直接)?(?:发给|交给|转给|派给|用|按|照|不|别|说|念|叫))')
SILENT = re.compile('(?:不用|不要|不必|无需|别).{0,4}(?:问|确认)')
MOST, LONGEST = 12, 80


def _path():
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')/'voice-habits.json'


@contextmanager
def _locked():
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield path


def rows():
    try:
        return json.loads(_path().read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return []


def add(text):
    """记一条，返回记不下的原因；说过的挪到最后，不重复记。"""
    text = re.sub('(?<=问)用户', '', ' '.join(text.split())).rstrip('。.；;')      # 这份是给用户自己看的
    if len(text) > LONGEST:                    # 截断会丢掉后半句的例外，意思就变了
        return '这条太长了，说短一点'
    with _locked() as path:
        kept = [row for row in rows() if row != text]
        if len(kept) >= MOST:
            return '记的规矩满了，先去掉一条再记'
        safe_save.write(path, json.dumps([*kept, text], ensure_ascii=False))
    return ''


def drop(text):
    """去掉一条，返回去掉的那句；对不上或对上好几条返回空。"""
    text = ' '.join(text.split()).rstrip('。.；;')
    with _locked() as path:
        kept = rows()
        found = [row for row in kept if row == text] or [row for row in kept if text and (text in row or row in text)]
        if len(found) != 1:
            return ''
        safe_save.write(path, json.dumps([row for row in kept if row != found[0]], ensure_ascii=False))
    return found[0]


def told():
    """接在前台开场提示后面。"""
    kept = rows()
    return '用户以前亲口定过的规矩，一直照办，前后冲突以后面的为准：'+'；'.join(f'{index}、{row}' for index, row in enumerate(kept, 1))+'。' if kept else ''
