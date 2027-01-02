"""停放与恢复：线卡在等人时把任务留在台账（state=parked），窗口可以关；恢复时写回新 pane。"""
import json
import re
import subprocess
import uuid
from datetime import datetime
from tower_app.features.web.core import fail_log

WAITING_ON = ('客户', '用户', '其他')
# 台账字段 -> proof.anchor 里对应的键；proof 是脚本侧采的，键名跟台账不完全同名
ANCHOR = {'old_pane': 'pane', 'cwd': 'cwd', 'runtime': 'runtime', 'session': 'session', 'terminal': 'terminal'}


def pane_agent(herdr, pane):
    """pane 里正在跑的会话 -> {runtime, session, cwd, terminal}；pane 不在或 herdr 异常返回 {}。

    只问 pane 号所在的这一个工作区：不指定时 herdr 只列当前工作区，别的 space 里的 pane 查不到，
    会被误当成「这个 pane 已经没了」。
    """
    ws = str(pane or '').split(':', 1)[0]
    if not re.fullmatch(r'w[A-Za-z0-9]+', ws):
        return {}
    try:
        p = subprocess.run([herdr, 'pane', 'list', '--workspace', ws],
                           capture_output=True, text=True, timeout=10)
        if p.returncode != 0:
            return {}
        for pn in json.loads(p.stdout)['result']['panes']:
            if isinstance(pn, dict) and pn.get('pane_id') == pane:
                return {'runtime': pn.get('agent') or '', 'cwd': pn.get('cwd') or '',
                        'session': (pn.get('agent_session') or {}).get('value') or '',
                        'terminal': pn.get('terminal_id') or ''}
    except Exception:
        fail_log.note()
    return {}


def _run_json(herdr, *args, timeout=10):
    """跑一条 herdr 命令 -> result 字典；失败/超时/非法 JSON 返回 {}（调用方自己保守处理）。"""
    try:
        p = subprocess.run([herdr, *args], capture_output=True, text=True, timeout=timeout)
        if p.returncode != 0:
            return {}
        got = json.loads(p.stdout or '{}').get('result')
        return got if isinstance(got, dict) else {}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return {}


def pane_gone(herdr, pane):
    """pane 是否确实已经不在了 -> (gone, 说明)。查不到、列表残缺一律不算已关闭。

    必须显式按工作区查：herdr 默认的 pane list 只覆盖当前工作区，别的 space 里的 pane
    查不到，会被误当成「已经关掉了」。
    """
    ws = str(pane or '').split(':', 1)[0]
    if not re.fullmatch(r'w[A-Za-z0-9]+', ws):
        return False, f'窗口号 {pane or "（空）"} 看不出工作区'
    spaces = _run_json(herdr, 'workspace', 'list').get('workspaces')
    ids = [w['workspace_id'] for w in spaces if isinstance(w, dict)] if isinstance(spaces, list) else None
    if not ids:
        return False, 'herdr 不可用或工作区列表无效'
    if ws not in ids:
        return True, ''  # 整个工作区没了，可信列表里确实没有它
    rows = _run_json(herdr, 'pane', 'list', '--workspace', ws).get('panes')
    if not isinstance(rows, list) or not rows:
        return False, 'herdr 返回的窗口列表为空或无效（不能当成窗口都已关闭）'
    if any(not isinstance(p, dict) or p.get('workspace_id') not in (None, ws) for p in rows):
        return False, 'herdr 返回的窗口列表残缺或混了别的工作区'
    return (pane not in {p.get('pane_id') for p in rows}), f'窗口 {pane} 仍在 herdr 里'


def load_proof(path):
    """脚本侧采好的证据文件 -> dict；读不到或形状不对返回 {}（没有证据就不写，之后一律 A）。"""
    if not path:
        return {}
    try:
        with open(path, encoding='utf-8') as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) and isinstance(got.get('anchor'), dict) else {}


def now_seconds():
    """proof 的口径是秒级本地时刻；台账 at 仍是分钟精度，两者各管各的，互不改写。"""
    return datetime.now().strftime('%Y-%m-%dT%H:%M:%S')


def cmd_park(api, args):
    """停放：记下等谁、等什么和恢复会话要用的信息，清空 pane；取不到会话 id 就拒绝（否则恢复不了）。"""
    api._require_id_schema()
    current = api._find(api._with_lock(lambda d: d, read_only=True), args.id)
    if current is None:
        raise LookupError(f'task id {args.id} 不存在')
    pane = current.get('pane') or ''
    # 读 herdr 放在锁外：它可能慢，不能占着台账锁
    info = pane_agent(api.HERDR, pane) if pane else {}
    proof = load_proof(getattr(args, 'proof_file', None))

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        if task.get('state') in ('closed', 'parked'):
            raise ValueError(f'task {args.id} 当前 state={task.get("state")}，不能停放')
        # 锁外读的身份必须仍是这条线现在的窗口：台账在中间换了 pane 就不能拿旧身份写停放记录
        if (task.get('pane') or '') != pane:
            raise ValueError(f'task {args.id} 的窗口在停放过程中变了（{pane} → {task.get("pane") or "空"}），'
                             '请重新停放')
        if pane and not info.get('session'):
            raise ValueError(f'取不到窗口 {pane} 里的会话身份（herdr 查不到），不能登记这份停放证据；'
                             '台账未改，确认窗口在跑后重试')
        # 台账里的旧 session 不当凭据：只认窗口里实际在跑的，或命令行显式给的
        session = args.session or info.get('session') or ''
        if not session:
            raise ValueError(f'task {args.id} 取不到会话 id，停放后恢复不了；用 --session 显式给')
        now = api._now()
        task['parked'] = {
            'at': now, 'waiting_on': args.waiting_on, 'waiting_for': args.waiting_for,
            'next_step': args.next_step or '', 'remind_after_days': args.remind_days,
            'runtime': args.runtime or info.get('runtime') or task.get('runtime') or '',
            'session': session, 'model': args.model or '', 'effort': args.effort or '',
            'cwd': args.cwd or info.get('cwd') or task.get('repo') or '',
            'worktree': args.worktree or '', 'old_pane': pane,
            'terminal': info.get('terminal') or '',
            # 每次停放一个新代次：关窗回执只有对得上这一代才被认，旧回执不能确认新一轮
            'generation': uuid.uuid4().hex[:12], 'at_precise': now_seconds(),
            'close': '', 'close_error': '', 'proof': proof or {},
        }
        task['state'], task['pane'], task['updated'] = 'parked', '', now
        task.setdefault('stages', []).append({'stage': '停放', 'at': now})
        return task
    return api._with_lock(mutate)


def cmd_park_confirm(api, args):
    """回填关窗结果：代次、身份锚点、herdr 实况三项都过才算已关闭；任一不成立就拒绝，台账不动。"""
    api._require_id_schema()
    if not args.closed and args.close_failed is None:
        raise ValueError('必须给 --closed（确认窗口已关）或 --close-failed <原因>')
    # 锁外先做便宜的核对：陈旧回执没必要去问 herdr
    current = api._find(api._with_lock(lambda d: d, read_only=True), args.id)
    parked = (current or {}).get('parked') or {}
    if current is not None and str(parked.get('generation') or '') != str(args.generation or ''):
        raise ValueError('停放代次不符（陈旧回执或不是这一次停放），台账未改')
    pane = str(parked.get('old_pane') or '')
    gone, why = pane_gone(api.HERDR, pane) if args.closed and pane else (False, '停放记录里没有旧窗口，无法核对')
    if args.closed and not gone:
        raise ValueError(f'{why}，不能确认已关闭；台账未改')

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        parked = task.get('parked')
        if task.get('state') != 'parked' or not isinstance(parked, dict):
            raise ValueError(f'task {args.id} 当前 state={task.get("state")}，不是停放的线')
        gen = str(parked.get('generation') or '')
        if not gen or gen != args.generation:
            raise ValueError('停放代次不符（陈旧回执或不是这一次停放），台账未改')
        bad = identity_mismatch(parked)
        if bad:
            raise ValueError('身份锚点与台账不一致（' + bad + '），台账未改')
        if args.closed:
            if str(parked.get('old_pane') or '') != pane:
                raise ValueError('停放记录里的旧窗口在确认过程中变了，台账未改')
            parked['close'], parked['close_error'] = 'closed', ''
            parked['closed_at'] = api._now()
        else:
            parked['close'] = 'failed'
            parked['close_error'] = str(args.close_failed or '').strip() or '关闭失败（未写原因）'
        task['updated'] = api._now()
        task.setdefault('stages', []).append(
            {'stage': '确认关闭' if args.closed else '关闭失败', 'at': task['updated']})
        return task
    return api._with_lock(mutate)


def identity_mismatch(parked):
    """台账字段与 proof 里记的原始身份逐项比对 -> 不符的字段名（空串表示一致）。"""
    anchor = ((parked or {}).get('proof') or {}).get('anchor') or {}
    return '、'.join(k for k, a in ANCHOR.items() if str(anchor.get(a) or '') != str(parked.get(k) or ''))


def cmd_unpark(api, args):
    """恢复：只认停放的线，写回新 pane，状态回 running，停放记录用完即删。"""
    api._require_id_schema()

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        if task.get('state') != 'parked':
            raise ValueError(f'task {args.id} 当前 state={task.get("state")}，只有停放的线能恢复')
        if not args.pane:
            raise ValueError('--pane 不能为空')
        if any(t is not task and t.get('state') != 'closed' and t.get('pane') == args.pane for t in data['tasks']):
            raise ValueError(f'pane {args.pane} 已被另一条未关的线占着')
        now = api._now()
        for key in ('pane', 'session', 'agent', 'runtime'):
            value = getattr(args, key, None)
            if value is not None:
                task[key] = value
        task.pop('parked', None)
        task['state'], task['updated'] = 'running', now
        task.setdefault('stages', []).append({'stage': '恢复', 'at': now})
        return task
    return api._with_lock(mutate)


def add_parsers(sub, api):
    sp = sub.add_parser('park')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('--waiting-on', choices=WAITING_ON, default='用户')
    sp.add_argument('--waiting-for', required=True)
    sp.add_argument('--next-step')
    sp.add_argument('--remind-days', type=int)
    for name in ('session', 'model', 'effort', 'cwd', 'worktree'):
        sp.add_argument(f'--{name}')
    sp.add_argument('--runtime', choices=api.RUNTIMES)
    sp.add_argument('--proof-file', help='脚本侧采好的关窗取证 JSON（park_proof.collect 的输出）')
    sp.set_defaults(func=lambda args: cmd_park(api, args))
    sp = sub.add_parser('park-confirm')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('--generation', required=True, help='本次停放的代次 token（park 写入的 parked.generation）')
    sp.add_argument('--closed', action='store_true', help='确认窗口已关闭；会核对 herdr 实况，仍在线就拒绝')
    sp.add_argument('--close-failed', nargs='?', const='', help='记录关闭失败原因，该线之后一律 A')
    sp.set_defaults(func=lambda args: cmd_park_confirm(api, args))
    sp = sub.add_parser('unpark')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('--pane', required=True)
    for name in ('session', 'agent'):
        sp.add_argument(f'--{name}')
    sp.add_argument('--runtime', choices=api.RUNTIMES)
    sp.set_defaults(func=lambda args: cmd_unpark(api, args))
