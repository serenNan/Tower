"""网页语音：只读 pi 回复，短句合成不落正文日志。"""
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import ROOT, log, operation, sid, voice_names as names, voice_step, voice_windows as windows
from .cast import CAST
from .voice_front_ctl import _folder, transcript as front_transcript

_WARM_LOCK = threading.Lock()
_warm = None                             # 已连好、等着念下一句的在线合成：（音色和快慢大小, 进程, 开始时间）
WARM_S = 25                              # 空等太久会变慢甚至断开，过期就重连

VOICES = {voice: head.get('edge') for voice, head in CAST.items()}      # 在线合成用哪个；本机的没有


SAID = '用户说：「'
NOTES = re.compile('（会话现状：|（口吻：|（你上一句没播完的是：')     # 系统附在用户话后面的内容
SEVERAL = re.compile('打开|点开|调出|切换|[切跳转]到|[切跳转]过去|带我|和|、|都|分别|各自|还有|然后|以及|另外|同时|所有|全部|每个|换|声音|嗓')


def said(text):
    """用户自己说的那部分。"""
    words = NOTES.split(text)[0].strip()
    return words.removeprefix(SAID).removesuffix('」') if words.startswith(SAID) else words


# 该跑的命令没跑、当成回答写了出来：念给他听像是办了，其实没办
TYPED = re.compile(r'\s*(?:python3 -m \S+ )?(?:send|open|look|tasks|voice|way|news|mac|improvise|remind|remember|forget|rouse)\s*["“「]')
UNDONE = '刚才那句没办成，再说一遍我就去办。'
# 前台自己答应往后都怎样（「好，往后先说是哪个会话」）；得真记下来了才能这么说。说事实的（「下次部署定在周五」）不算
_AGREED = r'(?:好的?|行|嗯+|对|是|知道了|明白了?|没问题)[，,、。：:\s]*(?:那)?我?(?:以后|往后|今后|之后|从现在起|从今以后|每次)'
PROMISE = re.compile(rf'(?:^|[。！!？?\n])\s*(?:{_AGREED}|(?:那)?我(?:以后|往后|今后|之后|下次|从现在起|每次)|(?:以后|往后|今后|之后|下次|从现在起|每次)我)(?!再说|可以|能)[^。！!？?\n]*(?:[。！!]|$)')
KEPT = re.compile(r'voice_dispatch\s+(?:remember|forget|news|voice|way|remind)\s')
UNKEPT = '不过这条我还没记下，要一直这样，就说「以后都这样」。'
_typed = None      # 页面每秒来取，同一句只记一次
# 「还没好。」这种开头的短句：在线声音在句号处停 0.6 秒，听着像卡住了，按逗号念只停 0.2 秒
SHORT = re.compile(r'(?<![^。！？!?])([^。！？!?，,；;：:]{1,8})。(?=.)')
MARKS = re.compile(r'\*\*|`|\n\s*AWAITING[:：][\s\S]*$')       # 排版符号没人看得到；末尾那行是写给看板的，不念
DETAIL = re.compile('详细|具体|展开|完整|全部念')


def clean_for_speech(text, limit=220):
    text = re.sub(r'```.*?(?:```|$)|~~~.*?(?:~~~|$)', ' ', text, flags=re.S)
    text = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'(?:https?://|(?<![\w/])(?:[A-Za-z]:|~|\.{1,2})?[/\\])[\w./%?&=:#~+@\\-]+', '', text, flags=re.ASCII)
    text = re.sub(r'(?m)^\s*(?:[-+]|\d+\.)\s+|[`*_#>|\[\]{}~]', '', text)
    text = ' '.join(text.split())
    size = 0
    for keep, char in enumerate(text):
        size += 1/3 if char.isascii() and char.isalpha() else 1      # 按念多久算：英文三个字母约等于一个汉字
        if size > limit+1e-6:
            break
    else:
        return text
    end = max(text.rfind(mark, 0, keep) for mark in '。！？.!?')
    if end < keep//2:                # 退到上一句会丢掉一大半：在后半截的逗号、词之间断开
        end = max([end, *(at for mark in '，,；;、 ' if (at := text.rfind(mark, 0, keep)) >= keep//2)])
    return text[:end+1 if end >= 0 else keep].rstrip('，,；;、 ')


def _python():
    return os.getenv('TOWER_VOICE_TTS_PYTHON') or ROOT/'phone-bridge/.venv/bin/python'


def _manner(pace, loud):
    return [f'{10+pace:+d}%', f'{loud:+d}%']


def prepare(voice, pace=0, loud=0):
    """用户一开口就先连好在线合成，回答出来时省下建连接的一两秒，偶尔限流重连也来得及。"""
    global _warm
    if voice in windows.VOICES and windows.warm(voice):
        return
    speaker = VOICES.get(voice)
    if not speaker or not Path(_python()).is_file():
        return
    way = speaker, *_manner(pace, loud)
    with _WARM_LOCK:
        if _warm and _warm[0] == way and _warm[1].poll() is None and time.monotonic()-_warm[2] < WARM_S:
            return
        if _warm and _warm[1].poll() is None:
            _warm[1].kill()
        try:
            _warm = way, subprocess.Popen([str(_python()), str(Path(__file__).with_name('voice_edge.py')), *way],
                                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL), time.monotonic()
        except OSError as error:
            _warm = None
            log('edge_tts 预连 '+type(error).__name__, -1)


def _from_warm(text, way):
    """用已连好的那个念；没有、太久或没念成都返回 None。"""
    global _warm
    with _WARM_LOCK:
        if not _warm or _warm[0] != way:
            return None
        (_, process, since), _warm = _warm, None
    if process.poll() is not None or time.monotonic()-since >= WARM_S:
        process.kill()
        return None
    start = time.monotonic()
    try:
        data = process.communicate(text.encode(), timeout=6)[0]
    except (OSError, subprocess.SubprocessError):
        process.kill()
        data = None
    log(f'edge_tts 预连 {time.monotonic()-start:.2f}s', 0 if data else -1)
    return data or None


def _online(text, speaker, pace=0, loud=0):
    """在线合成；很快就报错的再试一次，免得一句话突然换成本机那个声音。长句要七八秒，等满了还没好就不再试。"""
    python = _python()
    if not Path(python).is_file():
        log('edge_tts 不可用，改用本机', -1)
        return None
    for last in (False, True):
        try:
            result = subprocess.run([str(python), str(Path(__file__).with_name('voice_edge.py')), speaker, *_manner(pace, loud)],
                                    input=text.encode(), capture_output=True, timeout=12)
            code, why = result.returncode or (0 if result.stdout else -1), result.stderr.decode(errors='replace').strip()[-120:] or '空音频'
        except (OSError, subprocess.SubprocessError) as error:
            code, why, last = -1, type(error).__name__, True
        if not code:
            log('edge_tts', 0)
            return result.stdout
        log('edge_tts 合成失败 '+why+('，改用本机声音' if last else '，再试一次'), code)
        if last:
            break
    return None


def _local(text, pace=0, loud=0):
    """本机自带的声音，断网也能念。"""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/'voice.wav'
        args = ['/usr/bin/say', '-v', 'Tingting', *(['-r', str(round(175*(1+pace/100)))] if pace else []), '-o', str(path), '--data-format=LEI16@22050']
        if loud < 0:
            text = f'[[volm {(1+loud/100)**.5:.2f}]] '+text      # 本机声音只能往小调
        try:
            result = subprocess.run(args, input=text.encode(), capture_output=True, timeout=8)
            if result.returncode:
                log('say 合成失败', result.returncode)
                return None
            data = path.read_bytes()
            log('say' if data else 'say 空音频', 0 if data else -1)
            return data
        except (OSError, subprocess.SubprocessError) as error:
            log('say '+type(error).__name__, -1)
            return None


def _for_tts(text):
    """合成语音前把斜杠、艾特、中文短括号、连续引号洗成自然停顿，减少克隆声音吐字含糊。"""
    text = re.sub(r'(?<![A-Za-z0-9._%+-])@\s*(?=[\u4e00-\u9fffA-Za-z])', '艾特', text)
    text = re.sub(r'(?<=[\u4e00-\u9fff])[/／](?=[\u4e00-\u9fff])', '、', text)
    text = re.sub(r'[:：](?=[」』”])', '', text)
    text = re.sub(r'([」』”])([「『“])', r'\1、\2', text)
    text = re.sub(r'（([^（）]{1,30})）', r'，\1，', text)
    text = re.sub(r'[，,]{2,}', '，', text)
    text = re.sub(r'[，,]+([。！？!?；;：:])', r'\1', text)
    text = re.sub(r'([。！？!?；;：:])[，,]+', r'\1', text)
    return text.strip('，, ')


@operation
def synthesize(text, voice='xiaoyi', pace=0, loud=0):
    text = SHORT.sub(r'\1，', _for_tts(clean_for_speech(text)))
    if not text or not isinstance(voice, str) or voice not in VOICES:
        return None, None
    if VOICES[voice]:
        ready = _from_warm(text, (VOICES[voice], *_manner(pace, loud)))
        if ready:
            prepare(voice, pace, loud)            # 接着备好下一句的
        data = ready or _online(text, VOICES[voice], pace, loud)
        if data:
            return data, 'audio/mpeg'
    data = _local(text, pace, loud)
    return (data, 'audio/wav') if data else (None, None)


def at_once(voice):
    """这个声音这会儿能不能马上念；Windows 念的要先装好。"""
    return voice not in windows.VOICES or windows.state() == 'ready'


def speak(text, voice='xiaoyi', **how):
    """返回（声音, 类型, 是不是别人顶的）：Windows 那边没开、没装好、太久，这一句由晓伊顶上。"""
    own, words = voice in windows.VOICES, _for_tts(clean_for_speech(text))
    data = own and words and windows.say(voice, words, **how)
    return (data, 'audio/mpeg', False) if data else (*synthesize(text, voice=voice, **how), own)


def _session(pane):
    session = sid(pane)
    path = Path(session)
    if pane.get('agent_name'):
        folder = _folder(pane['agent_name']).resolve()
        if re.fullmatch(r'[\w-]+', session):
            path = next(folder.glob(f'*_{session}.jsonl'), None)
            if not path:
                return None
        if path.resolve().parent != folder:
            raise RuntimeError('前台记录目录不匹配')
    return path if path.suffix == '.jsonl' else None


def _msg_text(message):
    content = message.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(part['text'] for part in content if isinstance(part, dict)
                         and part.get('type') == 'text' and isinstance(part.get('text'), str))
    return ''


def _final_assistant(message):
    if message.get('role') != 'assistant':
        return False
    if message.get('stopReason') in ('aborted', 'error', 'toolUse'):
        return False
    content = message.get('content')
    if isinstance(content, list) and any(isinstance(p, dict) and p.get('type') in ('toolCall', 'tool_use') for p in content):
        return False
    return True


def _records(path):
    """会话记录尾部的（编号, 消息）列表；文件不存在返回 None。"""
    try:
        with path.open('rb') as stream:
            offset = max(0, stream.seek(0, 2) - 2_097_152)
            stream.seek(offset)
            lines = stream.readlines()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise RuntimeError('无法读取语音回复') from error
    records, pos = [], offset
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            pos += len(line)
            continue
        if isinstance(entry, dict) and isinstance(entry.get('message'), dict):
            records.append((str(entry.get('id') or pos), entry['message']))
        pos += len(line)
    return records


def prompts():
    """语音前台收到过的（编号, 消息），按先后；读不到返回空。"""
    path = front_transcript()
    records = path and _records(path) or []
    return [(rid, _msg_text(message).strip()) for rid, message in records if message.get('role') == 'user']


def _answer_text(message):
    """前台的一句回答；没当成对它说的话时只剩标点，模型偶尔把那个句号写成字也算。"""
    text = _msg_text(message).strip()
    words = re.split(r'(?:^|\n)\s*AWAITING', text)[0].strip()       # 看板用的尾注不念
    return '。' if text and words.strip('（）()。.「」') in ('', '句号') else words


def _sent(records, prompt):
    """前台只派一次活且已有结果：返回（编号, 要念的话），不等它复述。没发成的留给前台自己处理。"""
    calls = [part for _, message in records if message.get('role') == 'assistant' and isinstance(message.get('content'), list)
             for part in message['content'] if isinstance(part, dict) and part.get('type') == 'toolCall']
    if SEVERAL.search(said(prompt)) or len(calls) != 1 or not re.search(r'voice_dispatch\s+send\s', json.dumps(calls[0].get('arguments'))):
        return None
    for rid, message in records:
        if message.get('role') == 'toolResult':
            try:
                result = json.loads(_msg_text(message).strip().rsplit('\n', 1)[-1])
            except ValueError:
                return None
            if isinstance(result, dict) and isinstance(result.get('spoken'), str) and (result.get('ok') is True or result.get('needs_confirm') is True):
                return rid, result['spoken']
    return None


def _kept(records, rid):
    """说这句之前，这一轮有没有真记下什么（规矩、播报、声音、提醒）。"""
    ran, kept = set(), False
    for one, message in records:
        if message.get('role') == 'user':
            ran, kept = set(), False
        elif message.get('role') == 'assistant' and isinstance(message.get('content'), list):
            ran |= {part.get('id') for part in message['content'] if isinstance(part, dict) and part.get('type') == 'toolCall' and KEPT.search(json.dumps(part.get('arguments')))}
        elif message.get('role') == 'toolResult' and message.get('toolCallId') in ran:
            kept = kept or bool(re.search(r'"ok": ?true', _msg_text(message)))
        if one == rid:
            break
    return kept


def latest_reply(pane, *, after=None, prompt=None):
    busy = pane.get('agent_status') in ('working', 'busy', 'running')
    empty = dict(turn=None, last_id=None, text='', spoken='', busy=busy)
    path = _session(pane)
    records = path and _records(path)
    if records is None or not path:
        return empty
    last_id = records[-1][0] if records else None
    empty['last_id'] = last_id
    if after:
        idx = next((i for i, (rid, _) in enumerate(records) if rid == after), -1)
        if idx < 0:
            return empty
        records = records[idx+1:]
    if prompt is not None:
        want = said(prompt)
        user_idx = next((i for i, (_, m) in enumerate(records)
                         if m.get('role') == 'user' and said(_msg_text(m)) == want), -1)
        if user_idx < 0:
            return empty
        records = records[user_idx+1:]
        next_user = next((i for i, (_, m) in enumerate(records) if m.get('role') == 'user'), len(records))
        records = records[:next_user]
        sent = busy and _sent(records, prompt)
        if sent:
            return dict(turn=sent[0], last_id=last_id, text=sent[1], spoken=clean_for_speech(sent[1]), busy=False)
    for rid, message in reversed(records):
        if not _final_assistant(message):
            continue
        text, unkept = MARKS.sub('', _answer_text(message)).replace(names.WORK, ''), ''
        if TYPED.match(text):
            global _typed
            if _typed != rid:
                _typed = rid
                log('前台把命令写成了回答，没有跑', -1)
            text = UNDONE
        elif PROMISE.search(text) and not _kept(records, rid):
            unkept = UNKEPT
        if text:
            limit = 220 if DETAIL.search(prompt or '') else 90   # 默认只念开头，全文在页面上看
            return dict(turn=rid, last_id=last_id, text=text+unkept, spoken=clean_for_speech(text, limit)+unkept, busy=busy)
    step = busy and prompt is not None and voice_step.now(records)
    return dict(empty, step=step) if step else empty
