"""听写改错字：交给 DeepSeek 对着会话名和上一句对话改同音错字。限时，来不及、连不上、改得离谱都用原句。"""
import difflib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from pathlib import Path

from . import cast, log, voice_names as names, voice_risk as risk

# 只走国内直连线路，不碰限流国际线；润色三份并发、判断双路并发，谁先回用谁
MODELS = ('workbuddy/deepseek-v4.1-flash',)*3
WAIT_S = 1.5       # 识别在停顿 0.4 秒时就开始，有半秒和等停顿重叠
NO = re.compile('[不别没未勿莫甭]|取消|停|算了')
COUNT = re.compile('[0-9零一二两三四五六七八九十百]+(?=[号个条点章次天周月分遍段])')      # 第几个、几点：改了就不是一回事
MORE = '…'         # 句尾带这个：话没说完，等他接着说
# 停在这些字上就是没说完；宁可漏，漏了和以前一样，错了要白等两三秒
HALF = re.compile(r'(?:^|[，,。；;\s])(?:然后|但是|因为|所以|如果|而且|还有|比如|以及|或者|关于|就是|还有就是|我想说?|我要|我现在|就是我现在)$|(?:因为|如果|而且|但是|就是说|我想说|帮我|就是)$|'
                  r'(?:^|[，,。；;\s]|你|再|去|帮我|先)(?:(?:跟|给|让|叫|告诉|通知|把|对|问)(?:他|她|它|那个|这个|[^，,。；;\s]{1,12}(?:会话|那边|这边))|跟|给|让|告诉|通知|把)$')
LEAST = 5          # 「确认」「取消」「好的」这类短话不改：错不了几个字，改错了要命
PROMPT = '''你给语音听写改错字。说话的人在用中文指挥一批 AI 会话干活（派活、问进度、谈功能和界面）。听写会把字听成读音相近的别的字，你把它改回说话人真正说的那句。
规则：只换读音相近的错字，补明显漏掉的虚字；不增删意思，不润色，不回答。原句通顺、讲得通就一字不动。拿不准就不动。只输出改好的那一句。
话明显只说了一半、后面还有（停在「就是」「然后」「跟他」，或光说有件事却没说是什么事），在句尾加「…」；一句话意思已经完整就绝不加。
会话名（读音像就换成它）：%s
他常提的英文名：%s。听写会把它们写成读音相近的别的词；看那个词放在这句里通不通：那个词本来就有意思、放在这里说得过去（真在说云服务、代码、线材、电影、办公软件），就是他要说的，一字不动；放在这里说不通，或他显然在说派活的 AI、额度、看板这些，又只像其中一个，才换成它
常说的词：接入、润色、合并、部署、推送、分支、测试、待办、额度、负载、内存、界面、按钮、光效、听写、语音、截图、上下文、提示词、重启、预览、方案、总管、会话、token
常说的话：现在谁在等我；现在有几个会话在跑；某某做到哪了；让某某继续；跟某某说一声；打开某某；先别合并
例：把这个分之先推上去→把这个分支先推上去；按扭的颜色太浅了→按钮的颜色太浅了；他给的方按我看了没问题→他给的方案我看了没问题；把提示此改短一点→把提示词改短一点；用Codex审一下这段code→用Codex审一下这段code；把备份传到谷歌的cloud→把备份传到谷歌的cloud；再说一个问题，就是昨天那个→再说一个问题，就是昨天那个…'''
_pool = ThreadPoolExecutor(16, thread_name_prefix='voice-polish')
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # 本机服务，不走代理


def _provider():
    path = Path(os.getenv('TOWER_PI_MODELS') or Path.home()/'.pi/agent/models.json')
    return json.loads(path.read_text(encoding='utf-8'))['providers']['wb-local']


def _voices(text):
    """这句里有词和某个念字的声音同音：告诉模型，由它看意思定换不换；没有就什么都不说，免得把别的人名带偏。"""
    said, found = names._tokens(text), []
    for name in cast.called():
        keys = _sounds(name)
        for at in range(len(said)-len(keys)+1):
            heard = text[said[at][1]:said[at+len(keys)-1][2]]
            if heard != name and [part[0] for part in said[at:at+len(keys)]] == keys:
                found.append(f'「{heard}」和「{name}」同音，「{name}」是一个念字声音的名字：这句在说换声音、谁的声音、声线、声音模型、念得快慢，就换成「{name}」；在说牌子、人、大小或别的事就不动')
    return ''.join(f'提醒：{one}\n' for one in dict.fromkeys(found))


def ask(text, titles, before='', model=MODELS[0]):
    """模型改的那句；before 是上一句回答，有它才知道用户在接什么话。"""
    provider = _provider()
    said = (f'上一句对方说：{before[:120]}\n' if before else '')+_voices(text)+f'听写：{text}'
    body = dict(model=model, temperature=0, max_tokens=len(text)*2+40, thinking=dict(type='disabled'),
                messages=[dict(role='system', content=PROMPT % ('、'.join(names.spoken(title) for title in titles), '、'.join(names.ENGLISH))), dict(role='user', content=said)])
    request = urllib.request.Request(provider['baseUrl'].rstrip('/')+'/chat/completions', json.dumps(body).encode(),
                                     {'Content-Type': 'application/json', 'Authorization': 'Bearer '+str(provider.get('apiKey') or '')})
    with _direct.open(request, timeout=WAIT_S*2) as reply:
        return json.load(reply)['choices'][0]['message']['content'].strip().removeprefix('听写：').strip()


def _sounds(text):
    return [part[0] for part in names._tokens(text)]


def _alike(left, right):
    """两个音像不像：声母或韵母有一个一样，或只差 h 和 f（会、废）。"""
    return left[0] == right[0] or left[1:] == right[1:] or {left, right} == {'hui', 'fei'}


def _apart(one, two):
    """两句读音差多少个字：换字按读音像不像算，像的只算一点。"""
    row = list(range(len(two)+1))
    for i, left in enumerate(one, 1):
        last, row[0] = row[0], i
        for j, right in enumerate(two, 1):
            cost = 0 if left == right else .4 if _alike(left, right) else 1
            last, row[j] = row[j], min(row[j]+1, row[j-1]+1, last+cost)
    return row[-1]


def _steps(text, fixed):
    """改动过的每一处，从后往前：（原来那几个字, 现在那几个字, 现在的起止）；每个字是 (读音, 起, 止)。"""
    was, now = names._tokens(text), names._tokens(fixed)
    for step, a, b, c, d in reversed(difflib.SequenceMatcher(None, [part[0] for part in was], [part[0] for part in now], False).get_opcodes()):
        if step != 'equal':
            yield was[a:b], now[c:d], (now[c][1], now[d-1][2]) if d > c else (now[c-1][2] if c else 0,)*2


def _spell(text, fixed, titles):
    """模型把听错的英文名改了回来，原句那里读音也像：先在原句里换好，剩下的照样逐字核对。"""
    for was, now, _ in _steps(text, fixed):
        for name, start, end in now if was else ():
            spot = names.misheard(name, text, was, titles)
            if spot:
                text = text[:spot[0]]+fixed[start:end]+text[spot[1]:]
                break
    return text


def _put_back(text, fixed):
    """换上去的词读音根本不像（「提前」成了「界面」），是模型自己猜的：那几个字退回原样，别的照改。"""
    for was, now, (start, end) in _steps(text, fixed):
        if was and now and _apart([part[0] for part in was], [part[0] for part in now]) > max(len(was), len(now))*.6:
            fixed = fixed[:start]+text[was[0][1]:was[-1][2]]+fixed[end:]
    return fixed


def _swapped(text, heard, fixed, titles):
    """会话名、声音名被换了：原话里说对的没了，或凭空多出一个读着不像的。换错就会发错地方，比别的字管得严。heard：听错的英文名已经换好的原话。"""
    before, after, said = names._bare(text), names._bare(fixed), _sounds(heard)
    for piece in {names._bare(piece) for title in [*titles, *cast.called()] for piece in (names.spoken(title), *names._pieces(title))} - {''}:
        if piece in before:
            if piece not in after:
                return True
            continue
        keys = _sounds(piece)
        if piece in after and min((_apart(keys, said[at:at+len(keys)]) for at in range(max(1, len(said)-len(keys)+1))), default=9) > len(keys)*.3:
            return True
    return False


def sane(text, fixed, titles=()):
    """改过的能不能用：意思反了、危险字眼没了、像拍板的变得不像、编号和数字变了、读音差得远、整段多了少了、会话名换了的都不要。"""
    if not fixed or '\n' in fixed or not set(risk.hits(text)) <= set(risk.hits(fixed)) or any(
            find(text) != find(fixed) for find in (lambda words: len(NO.findall(words)), COUNT.findall, risk.assents)):
        return False
    heard = _spell(text, fixed, titles)
    if any(abs(len(was)-len(now)) > 2 for was, now, _ in _steps(heard, fixed)):
        return False
    one, two = _sounds(heard), _sounds(fixed)
    return re.findall('[a-z0-9]', heard.lower()) == re.findall('[a-z0-9]', fixed.lower()) and _apart(one, two) <= max(1, len(one)*.3) and not _swapped(text, heard, fixed, titles)


def halfway(text):
    return bool(HALF.search(text.rstrip('。，,.…、 ')))


def polish(text, titles, before=''):
    """改好的一句；没说完的句尾带 MORE。几条线路一起问，用最先回来又能用的。"""
    if len(_sounds(text)) < LEAST:
        return text
    began, more, trouble, wild = time.monotonic(), '', [], False
    asked = [_pool.submit(ask, text, titles, before, model) for model in MODELS]
    def said(what, code):
        log(f"听写改错字 {what}{'，没说完' if more else ''} {time.monotonic()-began:.2f}秒"+(f'，{len(trouble)} 份没成：{trouble[0]}' if trouble else ''), code)
    try:
        for done in as_completed(asked, WAIT_S):
            try:
                fixed = done.result()
            except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
                trouble.append(f'HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else type(error).__name__)
                continue
            more = MORE if fixed.endswith((MORE, '...')) else ''
            fixed = fixed.rstrip('….').rstrip() if more else fixed
            fixed = _put_back(_spell(text, fixed, titles), fixed)
            if fixed.replace(' ', '') == text.replace(' ', ''):      # 只动了空格的不算改
                fixed = text
            if sane(text, fixed, titles):
                said('没变' if fixed == text else '改了', 0)
                return fixed+more
            wild = True
        said('改得离谱不用' if wild else '失败', 0 if wild else -1)
    except TimeoutError:
        said('没赶上', 1)
    finally:
        for one in asked:
            one.cancel()
    return text+more
