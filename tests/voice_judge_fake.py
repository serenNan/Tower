"""假的快模型：测试不联网，只按几个字回答。真模型判得准不准看 tests/tools/voice_judge_exam.py。"""
import os
from unittest.mock import patch

from tower_plugins.voice.talk import voice_follow as follow, voice_judge as judge, voice_risk as risk

YES = '好', '可以', '行', '对', '对啊', '好的', '嗯', '发', '我都说了发，赶紧的', '确认吧', '那就确认', '确认发出去', '你妈呀！我操，确认发送。'
ASKS = '你发了没有', '你确定吗', '确认吗', '确认？', '先等等', '发了吗', '可以发吗？'
NO = '不确认', '先别发吧', '不用了', '取消吧'
FIX = '重启是停放', '不是部署，是测试'


real_worth = judge.worth


def risky(text, said='', awaiting='', rules=(), offered='', left=''):
    found = risk.hits(text) or risk.hits(said) or (risk.hits(awaiting) if risk.assents(text) and '看' not in text else [])
    return bool(found), found[0] if found else '普通的事'


def answer(prompt, text):
    text = text.strip('。！!，, ')
    return next((act for act, words in (('发', YES), ('不发', NO), ('问', ASKS), ('改', FIX)) if text in words), '别的')


def install(case):
    """整个用例里都用假的；谁漏接了就当没答上来，不会真去联网。"""
    case.enterContext(patch.dict(os.environ, {'TOWER_VOICE_PROMPT_OPT': '0'}))
    case.enterContext(patch.object(judge, '_ask', side_effect=OSError('测试不联网')))
    case.enterContext(patch.object(judge, 'worth', return_value=True))
    case.enterContext(patch.object(follow, 'LOOK_S', 5))      # 机器忙的时候也等得到
    return case.enterContext(patch.object(judge, 'risky', side_effect=risky)), case.enterContext(patch.object(judge, 'answer', side_effect=answer))
