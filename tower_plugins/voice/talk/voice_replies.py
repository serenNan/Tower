"""按需读取指定会话的公开问答，不读网页、不保存副本。"""
import json
import re
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import step_rows
from tower_app.features.web.core import mirror_transcript as transcript
from . import log, voice_judge as judge
from .voice_web_audio import clean_for_speech, said


_ORDER = re.compile(r'发给|发消息|跟.{0,10}说|告诉|转告|通知|派活|问一下|问下|帮我问|你问|去问|催|(?:让|叫|请).{0,10}(?:做|改|修|查|看|关|开|继续|停|部署|合并|问)')
_QUERY = re.compile(r'状态|进度|回复|答复|回答|怎么说|说了什么|说什么|查清|做完|完了吗|好了吗|卡点|卡在|任务|结果|怎么样|进展|慢')
_CN_NUM = {'2': '二两', '3': '三', '4': '四', '5': '五', '6': '六', '7': '七', '8': '八', '9': '九', '10': '十'}
_NUM_EDGE = '0-9A-Za-z零一二两三四五六七八九十百'
_AFTER_TITLE = r'(?:$|[，,。？！!?\s的现最刚回答说进状任卡结怎好完慢有没还那这])'


def _mentions(text, title, number):
    clean = re.sub(r'^#(?:[a-zA-Z]+|\d+)\s+', '', str(title or '')).strip()
    if len(clean) >= 3:
        if clean.isascii():
            if re.search(rf'(?<![0-9A-Za-z]){re.escape(clean)}(?![0-9A-Za-z])', text, re.I):
                return True
        elif re.search(re.escape(clean) + _AFTER_TITLE, text, re.I):
            return True
    num = str(number or '').strip().upper()
    if not num or num in ('1', 'E', 'I'):
        return False
    alts = [re.escape(num)] + ([f'[{_CN_NUM[num]}]'] if num in _CN_NUM else [])
    pat = '(?:' + '|'.join(alts) + ')'
    return bool(re.search(rf'(?:会话\s*{pat}(?![{_NUM_EDGE}])|(?<![{_NUM_EDGE}]){pat}\s*号(?![{_NUM_EDGE}]))', text, re.I))


def authorized(prompts, title, number):
    """独立核对这轮原话与已选目标；本句明确点名且纯只读查询直接放行，其余走快模型把关。没答上来返回 None。"""
    if not prompts:
        return False
    now_said = said(prompts[-1][1])[:500]
    if _mentions(now_said, title, number) and _QUERY.search(now_said) and not _ORDER.search(now_said):
        return True
    earlier = [said(text)[:160] for _, text in prompts[1:-1][-3:]]
    query = dict(会话名=title, 编号=number, 前几句=earlier, 本句=now_said)
    return judge.quick('会话问答授权', judge.rule('recap'), json.dumps(query, ensure_ascii=False),
                       lambda answer: {'查询': True, '不查': False}.get(answer.strip()))


def _kept(at, role, text):
    short = clean_for_speech(text, 100 if role == 'user' else 220)
    if not short:
        return None
    return at, {'提问': short} if role == 'user' else {'回复': short, '全文': clean_for_speech(text, len(text))}


def _agy_message(obj):
    if not step_rows.is_record(obj):
        return None
    src, kind = obj.get('source'), obj.get('type')
    at = obj.get('created_at')
    if src == 'USER_EXPLICIT' and kind == 'USER_INPUT':
        raw = obj.get('content')
        content = step_rows._clean_user(raw) if isinstance(raw, str) else ''
        role = 'user'
    elif src == 'MODEL' and kind == 'PLANNER_RESPONSE':
        calls = obj.get('tool_calls')
        if isinstance(calls, list) and calls:
            return None
        raw = obj.get('content')
        content = raw if isinstance(raw, str) else ''
        role = 'assistant'
    else:
        return None
    if not content.strip():
        return None
    item = transcript._classify(role, content)
    if not item or item[0] not in ('me', 'ai'):
        return None
    text = re.sub('\ue200.*?\ue201', '', item[2].split('\nAWAITING:')[0])
    return _kept(at, role, text)


def _message(obj):
    if not isinstance(obj, dict):
        return None
    if step_rows.is_record(obj):
        return _agy_message(obj)
    if obj.get('type') not in ('response_item', 'message', 'user', 'assistant', 'attachment'):
        return None
    entry = transcript._entry(obj)
    if not entry or entry[0] not in ('user', 'assistant'):
        return None
    role, content, at = entry
    if role == 'assistant' and obj.get('type') == 'response_item' and obj['payload'].get('phase') not in (None, 'final_answer'):
        return None
    if isinstance(content, list):
        blocks = [b for b in content if isinstance(b, dict)]
        if any(b.get('type') == 'tool_use' for b in blocks):
            return None
        allowed = ('text', 'input_text') if role == 'user' else ('text', 'output_text')
        content = '\n'.join(b['text'] for b in blocks if b.get('type') in allowed and isinstance(b.get('text'), str))
    if not isinstance(content, str) or not content.strip():
        return None
    item = transcript._classify(role, content)
    if not item or item[0] not in ('me', 'ai'):
        return None
    text = re.sub('\ue200.*?\ue201', '', item[2].split('\nAWAITING:')[0])
    return _kept(at, role, text)


def spoke(agent, session, since):
    """这个时刻之后，用户在这个会话里说过话没有，打字也算；点选项卡的回答不算在内。"""
    if not session:
        return False
    if agent == 'pi' and session.endswith('.jsonl'):
        session = Path(session).stem.rsplit('_', 1)[-1]
    try:
        path = transcript.transcript_path({'agent': agent, 'sid': session})
        if not path or not str(path).endswith('.jsonl'):
            return False
        for line in reversed(transcript._tail_lines(path)[0]):
            try:
                msg = _message(json.loads(line))
            except (ValueError, TypeError, AttributeError, KeyError):
                continue
            if not msg or not msg[0]:
                continue
            if datetime.fromisoformat(msg[0]).timestamp() < since:
                return False
            if '提问' in msg[1]:
                return True
    except (OSError, ValueError, TypeError, OverflowError, RuntimeError) as error:
        log('会话问答读取失败 '+type(error).__name__, -1)
    return False


def _midway(obj):
    """附带的提示，和还要接着动手时顺口说的一句：都不是这一轮的回复。"""
    message = obj.get('message')
    return obj.get('type') == 'attachment' or isinstance(message, dict) and (message.get('stop_reason') or message.get('stopReason')) in ('tool_use', 'toolUse')


def recent(agent, session, since=None, limit=6, every=False):
    """按时间线给前台，不猜问答对应关系；主动播报只认派活后的最后一条，另带没截短的「全文」。every：派活后每一轮的回复都要，带上时刻；读不到会话记录返回 None。"""
    if not session:
        return None if every else []
    if agent == 'pi' and session.endswith('.jsonl'):
        session = Path(session).stem.rsplit('_', 1)[-1]
    try:
        path = transcript.transcript_path({'agent': agent, 'sid': session})
        if not path or not str(path).endswith('.jsonl'):
            return None if every else []
        lines, _ = transcript._tail_lines(path)
        items = []
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                msg = _message(obj)
            except (ValueError, TypeError, AttributeError, KeyError):
                continue  # 正在追加的半行、格式不完整的条目
            if not msg:
                continue
            at, item = msg
            if every:
                if not at or (when := datetime.fromisoformat(at).timestamp()) < since:
                    break
                if '提问' in item or _midway(obj):
                    continue
                item['时刻'] = when
            elif since is not None:
                return [item] if at and datetime.fromisoformat(at).timestamp() >= since else [{}]
            if not every:
                item.pop('全文', None)
            items.append(item)
            if len(items) == limit:
                break
        return items[::-1]
    except (OSError, ValueError, TypeError, OverflowError, RuntimeError) as error:
        log('会话问答读取失败 '+type(error).__name__, -1)
        return None if every else []
