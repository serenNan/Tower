"""停放的线：从台账读 parked 任务出侧栏行；恢复时开新 pane 用原会话启动，再让 tasks.py 写回台账。"""
import html, json, os, threading, time

import tower_app.features.web.home.mirror_docs_index as dix
import tower_app.features.sessions.launch.mirror_new_session as ns
import tower_plugins.parking.park_handover as ph
import tower_plugins.parking.park_resume as pr
from tower_app.features.web.core.mirror_mask import mask

_RECENT, _REPEAT_SECONDS = {}, 30
_LOCK, _PENDING = threading.Lock(), object()  # A/B 共用：同一时刻只允许一条线真起一次
_SEEN = {}  # 上次读到的台账指纹和停放的线


def lines():
    """台账里停放的线，停得最久的在前；台账读不到返回 []。"""
    try:
        path = dix.tasks_path()
        st = path.stat()
        stamp = (str(path), st.st_mtime_ns, st.st_size)
        if _SEEN.get('stamp') == stamp:  # 侧栏每次渲染都会来问，台账没变就不重读
            return _SEEN['lines']
        ts = json.loads(path.read_text(encoding='utf-8')).get('tasks', [])
    except (OSError, ValueError, AttributeError):
        return []
    hit = [t for t in ts if isinstance(t, dict) and t.get('state') == 'parked' and isinstance(t.get('parked'), dict)]
    _SEEN.update(stamp=stamp, lines=sorted(hit, key=lambda t: str(t['parked'].get('at') or '')))
    return _SEEN['lines']


def _days(at, now):
    try:
        return max(0, int((now - time.mktime(time.strptime(at, '%Y-%m-%dT%H:%M'))) // 86400))
    except (TypeError, ValueError):
        return None


def _row(t, now):
    p, e = t['parked'], lambda s: html.escape(mask(str(s)))
    days = _days(p.get('at'), now)
    wait = f'等{p.get("waiting_on") or "用户"}：{p.get("waiting_for") or "未写"}' + (f' · 停 {days} 天' if days is not None else '')
    step = f'<small class="nx">下一步：{e(p["next_step"])}</small>' if p.get('next_step') else ''
    title = f'#{t.get("id")} {t.get("title") or ""}'
    # 不带 .pr：那是在线会话行的类，长按置顶、拖动排序都认它
    return (f'<div class="parked" data-hub="parked" data-search="{e(wait)}"><span class="pk">'
            f'<span class="nm">{e(title)}</span><small>{e(wait)}</small>{step}</span>'
            f'<button type="button" class="resume" data-resume="{e(t.get("id"))}">恢复</button></div>')


def rows(now=None):
    ts = lines()
    return '<h3>停放</h3>' + ''.join(_row(t, now or time.time()) for t in ts) if ts else ''


agent_args = pr.agent_args  # 兼容旧引用；实现在 park_resume


def _task(tid):
    return next((t for t in lines() if str(t.get('id')) == str(tid)), None)


def hint(data):
    """-> (200, {verdict, reason, hints})：B 只出建议，默认仍是 A；未确认不起任何东西。"""
    if not isinstance(data, dict) or set(data) != {'id'} or not isinstance(data['id'], (str, int)) or len(str(data['id'])) > 12:
        return ns._reply(400, error='参数无效')
    task = _task(data['id'])
    if task is None:
        return ns._reply(404, error='这条线不在停放里，可能已经恢复')
    problem = pr.need_sid(task['parked'])  # Codex 当前没有 B：不出建议，直接说清楚
    if problem:
        return ns._reply(200, verdict='A', reason=problem, hints=[])
    agent, record, snap = pr.evidence(task)
    v = ph.verdict(task, agent, record, snap)
    return ns._reply(200, verdict=v['verdict'], reason=v['reason'],
                     hints=ph.hints(task, ph.last_tokens(record), time.time()))


def resume(data):
    """POST /sessions/resume {id, mode, confirm}：默认 A；mode=b 必须当次确认。"""
    if not isinstance(data, dict) or not isinstance(data.get('id'), (str, int)) or len(str(data['id'])) > 12 \
            or set(data) - {'id', 'mode', 'confirm'}:
        return ns._reply(400, error='参数无效')
    mode = data.get('mode') or 'a'
    if mode not in ('a', 'b'):
        return ns._reply(400, error='参数无效')
    if mode == 'b' and data.get('confirm') is not True:  # hint 的资格不等于用户批准
        return ns._reply(400, error='换会话要你点一次确认，先出建议再确认')
    task = _task(data['id'])
    if task is None:
        return ns._reply(404, error='这条线不在停放里，可能已经恢复')
    problem = pr.problem(task) or (pr.need_sid(task['parked']) if mode == 'b' else '')
    if problem:
        return ns._reply(422 if mode == 'b' and not pr.problem(task) else 400, error=problem)
    if mode == 'b':
        return _once(data['id'], lambda: _with_pane(task, pr.start_b))
    return _once(data['id'], lambda: _with_pane(task, pr.start_a))


def _with_pane(task, runner):
    """开新 pane 起会话；出错保留 pane 让用户自己看，台账不动。"""
    pane = None
    try:
        before = ns._run('pane', 'list').get('panes') or []  # 建 tab 前的 pane 集合，用来认出唯一新 pane
        created = ns._run('tab', 'create', '--workspace', task['space'], '--cwd', os.path.realpath(task['parked']['cwd']),
                          '--label', f'#{task.get("id")} {task.get("title") or ""}'[:80], '--no-focus', timeout=15)
        pane = ns._new_pane(created, {'workspace': task['space']}, before)
        return runner(task, pane)
    except (RuntimeError, OSError) as e:
        return ns._reply(502, error=str(e) + ('；新 pane 已保留，台账未改' if pane else '；台账未改'), pane=pane)


def _once(tid, fn):
    """同一 task 只真起一次：并发连点在途时拒绝，失败结果也复用，避免再起一个孤儿会话。"""
    key, now = str(tid), time.monotonic()
    with _LOCK:  # 检查与占位在同一把锁里；否则两个并发请求会双双漏过
        hit = _RECENT.get(key)
        if hit and (hit[1] is _PENDING or now - hit[0] < _REPEAT_SECONDS):
            return _reply_busy() if hit[1] is _PENDING else hit[1]
        _RECENT[key] = (now, _PENDING)
    try:
        out = fn()
    except BaseException:
        with _LOCK:
            _RECENT.pop(key, None)  # 异常没产生会话，允许重试
        raise
    with _LOCK:  # 失败结果同样留住：失败时新 pane 已保留，重试会再开一个
        _RECENT[key] = (time.monotonic(), out)
    return out


def _reply_busy():
    return ns._reply(409, error='正在恢复这条线，请稍候再看结果')


def post_hint(handler, path):
    """B 建议：只读资格和提示，不改台账、不起会话。"""
    handler.reply(*hint(handler._json(256)), 'application/json')
    return True


def post(handler, path):
    handler.reply(*resume(handler._json(1024)), 'application/json')
    return True
