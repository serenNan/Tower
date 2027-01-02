"""听得懂意思的事交给快模型，照 rules/ 里的规则文档判断：这条指令要不要先问用户、用户那句算不算点头。没答上来返回 None，由调用的人往稳妥里办。"""
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from pathlib import Path

from . import log, voice_polish as polish

WAIT_S = 3
_pool = ThreadPoolExecutor(16, 'voice-judge')
HELPERS = '记账管家', '健康管家', '个人管家'      # 生活上的事直接找这三位，不绕总管
SELF = '语音助手'      # 专门改语音助手自己的那个会话：说语音的毛病和改进直接找它
ACTS = '发', '不发', '改', '问', '别的'


def rule(name):
    """规则写在 rules/ 里的文档，每次现读，改了马上生效；读不到返回空，quick 就当没答上来。"""
    try:
        return (Path(__file__).parent/'rules'/f'{name}.md').read_text(encoding='utf-8').strip()
    except OSError as error:
        log(f'规则文档 {name} 读不到 {type(error).__name__}', -1)
        return ''


def _ask(system, user, most, model, timeout=WAIT_S):
    provider = polish._provider()
    body = dict(model=model, temperature=0, max_tokens=most, thinking=dict(type='disabled'),
                messages=[dict(role='system', content=system), dict(role='user', content=user)])
    request = urllib.request.Request(provider['baseUrl'].rstrip('/')+'/chat/completions', json.dumps(body).encode(),
                                     {'Content-Type': 'application/json', 'Authorization': 'Bearer '+str(provider.get('apiKey') or '')})
    with polish._direct.open(request, timeout=timeout) as reply:
        return json.load(reply)['choices'][0]['message']['content'].strip()


def quick(what, system, user, read, most=40):
    """两条线路一起问，用最先回来又读得懂的；read 把回答读成结果，读不懂返回 None。都不行返回 None。what 只用来记日志。"""
    if not system:
        return None
    began, trouble = time.monotonic(), []
    models = list(dict.fromkeys(polish.MODELS))
    batch = models if len(models) > 1 else models * 2
    asked = [_pool.submit(_ask, system, user, most, model) for model in batch]
    found = None
    try:
        for done in as_completed(asked, WAIT_S):
            try:
                found = read(done.result())
            except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
                trouble.append(f'HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else type(error).__name__)
                continue
            if found is not None:
                break
            trouble.append('答非所问')
    except TimeoutError:
        trouble.append('没赶上')
    finally:
        for one in asked:
            one.cancel()
    # 瞬时 429 限流且还有时间余量时，退避半秒单线补试主模型一次，避免误判「没来得及看准」
    if found is None and models and trouble and all(item == 'HTTP 429' for item in trouble) and time.monotonic()-began < WAIT_S - 0.8:
        time.sleep(0.5)
        left = max(1.2, WAIT_S - (time.monotonic()-began))
        try:
            found = read(_ask(system, user, most, models[0], timeout=left))
        except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            trouble.append(f'HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else type(error).__name__)
    log(f'判断{what} {time.monotonic()-began:.2f}秒'+(f'，{len(trouble)} 份没成：{trouble[0]}' if trouble else ''), 0 if found is not None else -1)
    return found


def _flat(text, most=600):
    """一栏一行，免得内容里的换行冒充另一栏。"""
    return ' '.join(str(text or '').split())[:most]


def _verdict(line):
    found = re.fullmatch(r'(.*?)\s*[｜|]\s*(不?问)[。.]?', line.strip())
    return found and (found[2] == '问', re.sub(r'[，,。；;「」！!？?\s]+', '', found[1])[:16])


def _meaning(line):
    found = re.fullmatch(rf'.*[｜|]\s*({"|".join(ACTS)})[。.]?', line.strip())
    return found and found[1]


def mend(name, text, more):
    """把他补的、改的并进等确认的那条，返回新的整条；改不了返回空串，没答上来返回 None。"""
    if len(text) > 600:
        return ''
    def read(line):
        line = line.strip().strip('「」')
        return None if not line or '\n' in line else '' if line.startswith('改不了') else line
    return quick('改成什么', rule('mend'), f'收件人：{_flat(name)}\n原来那条：{_flat(text)}\n他说：{_flat(more, 300)}', read, 500)


def risky(text, said='', awaiting='', rules=(), offered='', left=''):
    """要不要先问用户：返回（要不要, 会做什么事）；没答上来返回 None。offered：助手刚问他要不要办的那句，他这句是接着答的。left：更早念过全文、他没定就作废的那条。"""
    if len(text) > 600:          # 看不全就不替他做主
        return None
    parts = ('指令', text), ('用户原话', said), ('对方在等用户定', _flat(awaiting, 4000)), ('用户定过的规矩', '；'.join(rules)), ('助手刚问的', offered), ('刚才问过、还没发的那条', left)
    return quick('要不要先问', rule('risk'), '\n'.join(f'{name}：{_flat(part, 4000)}' for name, part in parts if part), _verdict)


def helper(text):
    """要发给个人总管的这句，是不是哪位管家的事、或是说语音助手自己的：名字，都不是返回空串；没答上来返回 None，照旧给总管。"""
    if len(text) > 600:
        return ''
    def read(line):
        found = re.fullmatch(rf'.*[｜|]\s*({"|".join((*HELPERS, SELF))}|都不是)[。.]?', line.strip())
        return found and ('' if found[1] == '都不是' else found[1])
    return quick('是不是管家的事', rule('life'), f'用户这句：{_flat(text)}', read)


def worth(title, said):
    """会话停下时写的这段，要不要主动念给用户：True、False；没答上来返回 None。"""
    said = _flat(said, len(said))
    said = said if len(said) <= 900 else said[:400]+' …… '+said[-450:]      # 做没做完常写在结尾
    def read(line):
        found = re.fullmatch(r'.*[｜|]\s*(不?念)[。.]?', line.strip())
        return found and found[1] == '念'
    return quick('该不该念', rule('news'), f'会话：{_flat(title, 60)}\n它写的：{said}', read)


def answer(prompt, text):
    """等确认时用户说的这句是什么意思：ACTS 里的一个；没答上来返回 None。"""
    return quick('算不算点头', rule('reply'), f'刚问的：{_flat(prompt, 300)}\n用户说：{_flat(text, 300)}', _meaning)
