"""恢复一条停放线时的窗口侧动作：起 tab、认 pane、起会话、等就绪、发提示、认新会话身份。

为什么单独一份：这些都是「对 herdr 动真格」的动作（建窗口、起 agent、发 prompt），
失败时台账与窗口的状态必须能对上，所以每个动作都自己先核再动、认不出就拒、不猜。
恢复流程（绑代次/分号/ACK/收尾）在 `park_resume_chain`，这里只管窗口本身。

发提示为什么要读回确认：herdr 把正文写进输入框后才补一个回车，机器忙或正文长（交接提示两三行）时
那个回车会被终端吞掉——它照样返回成功，字却留在输入框里。旧实现只调一次就往下等 ACK，于是作业
卡在 awaiting_ack，得人工去按回车（真事故：park 8467b13f）。所以这里照 open_line 的派发套路：
发完轮询到会话真的动了才算提交；仍停在输入框就只补按 Enter（最多几次），正文一个字都不重发。
"""
import json
import os
import re
import subprocess
import sys
import time
import uuid

from tower_app.features.sessions import ai
import tower_app.features.sessions.session_live as session_live
from tower_app.features.web.chat import mirror_send as mirror_send

SAFE_ARG = re.compile(r'(?!-)[\w./:@+=-]+')
MISSING_ARG = ('', '未记录', '未配置')

PANE_RE = re.compile(r'^[A-Za-z0-9_]+:p[A-Za-z0-9]+$')
NAME_RE = re.compile(r'[a-z][a-z0-9_-]*')
SESSION_POLLS, SESSION_EVERY = 12, 0.5  # 起会话后会话号常晚几秒才有：最多等约 6 秒再判死
SHELL_POLLS, SHELL_EVERY = 10, 1.0  # 新窗口的壳通常一两秒就绪，忙的时候更久
PROMPT_ENTERS = mirror_send.ENTERS  # 回车被吞时最多补几次（与网页发送同一口径）
PROMPT_WAIT = 0.4  # 每次读回前的等待，先让终端把字和回车消化完
WORKING = ('working', 'blocked')  # 这两个状态说明这一轮真进去了，不再补回车


class Refused(RuntimeError):
    pass


def herdr_result(*argv, timeout=60):
    herdr = os.environ.get('HERDR_BIN_PATH') or os.path.expanduser('~/.local/bin/herdr')
    out = subprocess.run([herdr, *argv], capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise Refused((out.stderr or out.stdout or 'herdr 失败').strip()[:400])
    try:
        return json.loads(out.stdout or '{}').get('result') or {}
    except ValueError:
        raise Refused('herdr 返回的不是 JSON') from None


def panes(workspace=''):
    try:
        return session_live.panes(workspace)
    except RuntimeError as e:
        raise Refused(str(e)) from None


def new_pane(space, cwd, label):
    """建一个 tab 并在里面认出唯一的新 pane；认不出就拒，不留半个会话。"""
    before = {p.get('pane_id') for p in panes(space)}
    created = herdr_result('tab', 'create', '--workspace', space, '--cwd', os.path.realpath(cwd),
                           '--label', label[:80], '--no-focus', timeout=20)
    tab = created.get('tab') if isinstance(created, dict) else None
    if not isinstance(tab, dict) or not isinstance(tab.get('tab_id'), str):
        raise Refused('新建标签页返回信息无效')
    root = created.get('root_pane')
    fresh = [root] if isinstance(root, dict) else panes(space)
    kids = [p.get('pane_id') for p in fresh if isinstance(p, dict)
            and p.get('tab_id') == tab['tab_id'] and p.get('pane_id') not in before]
    if len(kids) != 1 or not PANE_RE.fullmatch(str(kids[0])):
        raise Refused('新标签页建好了，但认不出唯一的新窗口')
    return kids[0]


def start(pane, runtime, tail, name):
    """起会话并确认就绪；名字被占用就换生成名重试一次。"""
    names = ([name] if name else []) + ['parking-' + uuid.uuid4().hex[:12]]
    got = None
    for i, candidate in enumerate(names):
        try:
            got = _start_when_ready(candidate, runtime, pane, tail)
            break
        except Refused:
            if i == len(names) - 1:
                if _asking(pane):
                    raise Refused('新工具停在确认框（多半在问要不要信任这个文件夹），请到新窗口里确认后再重试') from None
                raise
    if not isinstance(got, dict) or got.get('interactive_ready') is not True or got.get('pane_id') != pane:
        raise Refused('新窗口建好了，但无法确认会话已就绪；窗口保留，台账未改')


def _asking(pane):
    """新会话是不是停在自己的确认框上；读不到就当不是。"""
    try:
        return (herdr_result('agent', 'get', pane, timeout=10).get('agent') or {}).get('agent_status') == 'blocked'
    except (Refused, OSError, subprocess.SubprocessError):
        return False


def _start_when_ready(name, runtime, pane, tail):
    """刚建好的窗口里壳可能还没起来（herdr 说不是可用的 shell）：等一等再起，有上限。"""
    for i in range(SHELL_POLLS):
        try:
            return herdr_result('agent', 'start', name, '--kind', runtime, '--pane', pane,
                                *(['--'] + list(tail) if tail else []), timeout=60).get('agent')
        except Refused as exc:
            if 'agent_pane_busy' not in str(exc) or i == SHELL_POLLS - 1:
                raise
            time.sleep(SHELL_EVERY)


def prompt(pane, text, timeout=30):
    """发交接提示并确认真的提交了：还停在输入框就只补按 Enter（最多 PROMPT_ENTERS 次），正文只发一次。

    判提交的凭据是「会话动起来」或「输入框不再是这条」；读不到输入框就停手，绝不盲按。
    补满仍卡在框里就当场拒，保留窗口与台账可原地重试，不假装成功再干等 ACK 超时。
    """
    from tower_app.features.sessions import session_gate
    ok, why, pane = session_gate.ensure_awake(pane)
    if not ok:
        raise Refused(why)
    runtime = str((session_live.pane_agent(pane) or {}).get('runtime') or '')
    if why := ai.no_send(runtime):
        raise Refused(why)
    parser = ai.fact(runtime, 'input_text')
    herdr_result('agent', 'prompt', pane, text, timeout=timeout)
    for attempt in range(PROMPT_ENTERS + 1):
        time.sleep(PROMPT_WAIT)
        if _started(pane):
            return
        if parser is None:
            return
        box = _box(pane, parser)
        if not _stuck(box, text):  # 已空 / 已换成别人的字 / 读不到：都不该再按键
            return
        if attempt >= PROMPT_ENTERS:
            break
        herdr_result('agent', 'send-keys', pane, 'Enter', timeout=10)
    raise Refused(f'交接提示只进了 {pane} 的输入框没提交（补按 {PROMPT_ENTERS} 次 Enter 仍停在框里），'
                  '窗口与台账都保留：到 Mac 上确认或删掉输入框里的字，再原地重试恢复')


def _stuck(box, text):
    """输入框里还是这条提示：全等，或是它被终端折叠成的粘贴占位。

    多行正文（交接提示都是两三行）Claude/pi 不收明文，输入框只显示 `[Pasted text #N +M lines]`；
    这种占位必须照样补回车，否则修复恰好在故障发生的场景下失效。
    """
    plain = str(box or '').strip()
    if not plain:
        return False
    if _squash(plain) == _squash(text):
        return True
    return bool(mirror_send.FOLDED_LINES.fullmatch(plain)) or plain.startswith(mirror_send.RESIDUE)


def _started(pane):
    """会话进入 working/blocked = 这一轮真进去了；读不到状态就当没动（不猜）。"""
    got = herdr_result('agent', 'get', pane).get('agent') or {}
    return isinstance(got, dict) and got.get('agent_status') in WORKING


def _box(pane, parser):
    """读回输入框当下的内容；读屏失败/认不出框返回 None（调用方据此停手、不按键）。"""
    screen = _screen(pane)
    if not screen:
        print(f'[park-resume] {pane} 读不到屏幕，不再补回车', file=sys.stderr)
        return None
    box = parser(screen)
    if box is None:
        print(f'[park-resume] {pane} 认不出输入框，不再补回车', file=sys.stderr)
    return box


def _screen(pane):
    herdr = os.environ.get('HERDR_BIN_PATH') or os.path.expanduser('~/.local/bin/herdr')
    try:
        got = subprocess.run([herdr, 'pane', 'read', pane, '--source', 'visible', '--ansi'],
                             capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f'[park-resume] 读屏失败（{pane}）：{exc}', file=sys.stderr)
        return ''
    if got.returncode:
        print(f'[park-resume] 读屏退出 {got.returncode}（{pane}）：{(got.stderr or "").strip()[:120]}',
              file=sys.stderr)
        return ''
    return got.stdout


def _squash(text):
    return ''.join(str(text or '').split())


def session_of(pane):
    """新会话的会话 id：起会话后通常要过几秒 herdr 才报，短轮询等到再判，不再一次读不到就判死。"""
    for i in range(SESSION_POLLS):
        got = herdr_result('agent', 'get', pane).get('agent') or {}
        value = session_live.row_session(got)
        if value:
            return value
        if i < SESSION_POLLS - 1:
            time.sleep(SESSION_EVERY)
    raise Refused(f'读不到新窗口 {pane} 的会话身份，无法确认恢复')


def reuse_pane(rec, space):
    """上次恢复已登记过窗口 -> 先确认它还活着、归属没变，才复用；不匹配就拒（绝不新开一个顶替）。"""
    resume = (rec.get('resume') or {}) if isinstance(rec.get('resume'), dict) else {}
    pane = str(resume.get('created_pane') or '')
    if not pane:
        return ''
    if not PANE_RE.fullmatch(pane) or pane.split(':', 1)[0] != space:
        raise Refused(f'台账里登记的恢复窗口 {pane} 与这次 space {space} 不符，拒绝复用；请人工清理后重试')
    live = session_live.pane_agent(pane)
    if not live:
        raise Refused(f'台账里登记的恢复窗口 {pane} 已经不在 herdr 了，不能当「上次那个」复用；'
                      f'请先清理这条恢复的在途登记再重试')
    return pane


def transcript_of(session, pane):
    """新会话的 jsonl：先按会话 id 找，找不到再退回 herdr 给的原值（不猜别的会话）。"""
    import tower_app.features.sessions.session_evidence as session_evidence
    hits = session_evidence.session_paths(session)
    if hits:
        return hits[0]
    got = herdr_result('agent', 'get', pane).get('agent') or {}
    raw = ((got.get('agent_session') or {}) or {}).get('value')
    return str(raw) if isinstance(raw, str) and raw.endswith('.jsonl') else ''


def pane_known(pane):
    return session_live.pane_exists(pane)


def _safe_arg(value):
    value = str(value or '')
    return value if SAFE_ARG.fullmatch(value) else ''


def agent_args(origin):
    """按原运行时/原模型/原档位/原角色拼起会话参数；缺项直接拒。"""
    origin = origin or {}
    runtime = str(origin.get('runtime') or '').strip()
    model, effort = _safe_arg(origin.get('model')), _safe_arg(origin.get('effort'))
    role = str(origin.get('role') or '').strip()
    provider = _safe_arg(origin.get('provider'))
    profile = _safe_arg(origin.get('profile'))
    if runtime not in ('claude', 'codex', 'pi', 'opencode'):
        raise Refused(f'运行时 {runtime or "未记录"} 不支持自动恢复，请上级手工接手')
    if runtime == 'opencode':
        raise Refused('运行时 opencode 不支持自动恢复（没有可核的模型证据），请上级手工接手')
    if model in MISSING_ARG or not model:
        raise Refused('停放记录里没有模型（未记录），不能在不知道原模型的情况下另起一个会话')
    if effort in MISSING_ARG or not effort:
        raise Refused('停放记录里没有思考档位（未记录），不能拿默认档位顶替')
    if role not in MISSING_ARG and runtime != 'claude':
        raise Refused(f'停放记录里有角色（role={role}），但 {runtime} 起会话不支持 --agent，'
                      f'角色没法忠实恢复；请在 claude 里接手或改派人工')
    tail = []
    if runtime == 'claude':
        if not ai.can('claude', 'model_args'):
            raise Refused(ai.why_lost('claude'))
        tail += ai.call('claude', 'model_args', model, effort)
        if role not in MISSING_ARG:
            if not NAME_RE.fullmatch(role):
                raise Refused(f'停放记录里的角色 {role!r} 不是合法的 claude 角色名')
            tail += ['--agent', role]
    elif runtime == 'codex':
        if not ai.can('codex', 'model_args'):
            raise Refused(ai.why_lost('codex'))
        tail += ['-m', model, '-c', f'model_reasoning_effort={effort}']
        if profile:
            tail += ['-p', profile]
    else:
        tail += ['--model', model, '--thinking', effort]
        if provider:
            tail += ['--provider', provider]
    return tail


def pane_ids(workspace=''):
    return {p.get('pane_id') for p in panes(workspace) if isinstance(p, dict)}


def close_children(parent_pane):
    """先收登记在 parent_pane 下的空闲执行者窗口；有在干活的就一个也不关。"""
    import tower_app.features.sessions.session_children as session_children
    try:
        kids = session_children.children(parent_pane)
    except LookupError as exc:
        raise Refused(str(exc)) from exc
    if not kids:
        return []
    why = session_children.busy_reason(kids)
    if why:
        raise Refused(why)
    closed = []
    for kid in kids:
        ws = kid.split(':')[0]
        if kid not in pane_ids(ws):
            continue
        herdr_result('pane', 'close', kid, timeout=30)
        if kid in pane_ids(ws):
            raise Refused(f'执行者窗口 {kid} 关了还在，未继续关主窗口')
        closed.append(kid)
    return closed
