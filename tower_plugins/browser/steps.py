"""steps：一次交一串动作。全部校验完才开工，逐步走原有通道，遇错即停。"""
import time

MOST = 20
# 整串的时间上限：再长，调用方那头就先断了。
BUDGET = 55
# 这些动作做完旧引用就作废，后面不能再接步骤。
LAST_ONLY = ('snapshot', 'fill_click', 'navigate', 'new_tab', 'back', 'forward', 'reload', 'tab', 'company', 'release')
# 这些会把前面填的交出去、往下推进：前面有没对上的，先停下来核对。
ACTING = ('click', 'press', 'fill_click', 'login', 'upload')
FIELDS = {'action', 'ref', 'text', 'next_ref', 'url', 'x', 'y', 'files'}
SHORT = ('ok', 'value', 'selected', 'clicked', 'checked', 'matched', 'note', 'appeared', 'navigated', 'url', 'path',
         'uploaded', 'opened', 'downloaded', 'downloading', 'download_failed')


def plan(steps, prepare):
    """-> 每一步发给 Mac 的参数；有一步不合规就整串不做。"""
    if not isinstance(steps, list) or not 2 <= len(steps) <= MOST:
        raise ValueError(f'steps 要给 2–{MOST} 步')
    payloads = []
    for number, step in enumerate(steps, 1):
        action = step.get('action') if isinstance(step, dict) else None
        try:
            if not isinstance(action, str) or step.keys() - FIELDS or action == 'steps':
                raise ValueError('每步是 action 加它自己的参数，不能嵌套 steps')
            if action in LAST_ONLY and number < len(steps):
                raise ValueError('做完旧引用会失效，只能放最后一步')
            payloads.append(prepare(**step))
        except ValueError as error:
            raise ValueError(f'第 {number} 步（{action}）：{error}；整串都没做') from error
    return payloads


def _clip(value):
    if isinstance(value, list):
        return [_clip(item) for item in value]
    return value[:200] if isinstance(value, str) else value


def _stale_after_moving(payload):
    """引用、截图坐标、不写引用的按键，都是对着跳转前那一页的。"""
    return bool(payload.get('ref')) or payload['action'] in ('click', 'hover', 'press')


def _doubt(action, reply):
    """-> 做是做了，但和要的不完全一样：格式化过的数字日期、没确认上的选项。"""
    if reply.get('matched') is False:
        return f'网页把内容改成了「{_clip(reply.get("value", ""))}」'
    if action == 'select' and 'clicked' in reply and 'selected' not in reply:
        return '点了选项，但没看到框里变成它'
    return ''


def run(payloads, send, limit):
    started, done, results, doubts, last, error = time.monotonic(), 0, [], [], {}, ''
    for number, payload in enumerate(payloads, 1):
        action = payload['action']
        if doubts and action in ACTING:
            error = f'{"；".join(doubts)}。请先核对，后面的步骤没做'
            break
        # 宁可停在完整的一步之后，也别做到一半被调用方掐掉。
        if time.monotonic() - started + limit(action) > BUDGET:
            error = f'时间不够，停在第 {done} 步之后，剩下的重新发'
            break
        try:
            last = send(payload)
        except (OSError, RuntimeError, ValueError) as failure:
            last = dict(ok=False, error=str(failure))
        results.append(dict(action=action, **{key: _clip(last[key]) for key in SHORT if key in last}))
        if not last.get('ok'):
            error = f'第 {number} 步（{action}）：{last.get("error") or "未成功"}'
            break
        done = number
        if doubt := _doubt(action, last):
            doubts.append(f'第 {number} 步（{action}）{doubt}')
        if last.get('navigated') and any(map(_stale_after_moving, payloads[number:])):
            error = f'第 {number} 步之后页面已跳转，后面的步骤没做；请重新读取页面'
            break
    answer = dict(ok=done == len(payloads), done=done, left=len(payloads) - len(results), results=results, last=last)
    if error:
        answer['error'] = error
    return answer
