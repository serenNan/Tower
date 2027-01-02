"""一键开线里的 herdr 动作：命令构造（dry-run 复用）+ 执行 + 读回核对。"""
import json
import os
import re
import sys
import time

from tower_app.features.sessions import claude_models
from tower_plugins.hub.dispatch import open_line_shell as sh
from tower_plugins.hub.dispatch.open_line_shell import StepError
from tower_app.features.sessions import ai
from tower_app.features.web.chat import mirror_draft

POLL_TRIES, POLL_EVERY = 30, 1.0  # 会话标题轮询：最多约 30 秒
SESSION_EARLY_TRIES, SESSION_LATE_TRIES = 10, 30  # agent_session：起 agent 后最多等约 10 秒；派发任务书后再等约 30 秒
READY_TRIES, READY_EVERY = 50, 0.5  # 等 agent interactive_ready：最多约 25 秒（兼顾高负载冷启动）
RENAME_ENTER_DELAY = 0.3  # /rename send-text 与 Enter 之间停顿，防高负载吞回车
HOOKS_TRIES = 3
LOG_FILE = 'open_line.log'
PROMPT_ENTER_RETRIES = 3  # 任务书卡输入框时最多补按 Enter 次数（绝不重发文本）
PROMPT_CONFIRM_DELAYS = (0.5, 0.8, 1.0, 1.2, 1.5, 1.5, 2.0, 2.0, 2.0, 2.0)  # 派发/补按 Enter 后读回前等待秒数（共约 14.5 秒：号池冷启动会先起 MCP 再提交）
BUSY_MARK = 'esctointerrupt'  # 屏幕出现「esc to interrupt」表示 agent 正在启动/思考，任务书还没被吃掉
SESSION_RENAME = {'claude': '/rename', 'pi': '/name'}  # 其余没有会话名，跳过会话内改名


def agent_args(kind, model, effort, sid=None):
    """起 agent 的附加参数（与 dispatch_roles.py 打印的起法一致）。"""
    if kind in ('agy', 'codex', 'claude'):
        try:
            return ai.need(kind, 'model_args', model, effort)
        except RuntimeError as error:
            raise StepError('2 起 agent', str(error)) from None
    parts = [('--model', model), ('--thinking' if kind == 'pi' else '--effort', effort)]
    return [x for flag, v in parts if v for x in (flag, v)]


def tab_create_cmd(ws, cwd):
    return ['herdr', 'tab', 'create', '--workspace', ws, '--label', '新线', '--cwd', cwd]


def agent_start_cmd(name, kind, pane, model, effort, sid=None):
    extra = agent_args(kind, model, effort, sid)
    return ['herdr', 'agent', 'start', name, '--kind', kind, '--pane', pane] + (['--'] + extra if extra else [])


def agent_get_cmd(name):
    return ['herdr', 'agent', 'get', name]


def rename_cmds(pane, tab, kind, label):
    cmds = [['herdr', 'pane', 'rename', pane, label], ['herdr', 'tab', 'rename', tab, label]]
    if kind in SESSION_RENAME:
        cmds += [['herdr', 'pane', 'send-text', pane, f'{SESSION_RENAME[kind]} {label}'],
                 ['herdr', 'pane', 'send-keys', pane, 'Enter']]
    return cmds


def verify_cmds(pane, tab):
    return [['herdr', 'pane', 'get', pane], ['herdr', 'tab', 'get', tab]]


def prompt_cmds(name, pane, brief_path):
    return [['herdr', 'agent', 'prompt', name, f'先读任务书 {brief_path} 然后照做']]


def close_cmd(pane):
    return ['herdr', 'pane', 'close', pane]


def _exec(step, argv):
    rc, out, err = sh.run(argv)
    if rc != 0:
        raise StepError(step, f'{" ".join(argv[:3])} 退出 {rc}：{(err or out).strip()[:200]}')
    return out


def _result(step, argv):
    out = _exec(step, argv)
    try:
        return json.loads(out)['result']
    except (ValueError, KeyError, TypeError):
        raise StepError(step, f'{" ".join(argv[:3])} 输出不是预期 JSON：{out.strip()[:200]}')


def tab_create(ws, cwd):
    step = '1 建 tab'
    res = _result(step, tab_create_cmd(ws, cwd))
    try:
        return res['root_pane']['pane_id'], res['tab']['tab_id']
    except (KeyError, TypeError):
        raise StepError(step, '返回里没有 root_pane.pane_id / tab.tab_id')


def start_agent(name, kind, pane, model, effort, sid=None):
    _exec('2 起 agent', agent_start_cmd(name, kind, pane, model, effort, sid))


def wait_session(name, tries, kind='', since=None, brief_path=''):
    """轮询 agent get 最多 tries 次，拿到 agent_session.value 就返回，超时返回空串。

    session 不一定能及时出现（有的要等第一条提示处理后才有，非 Tower 目录里甚至一直没有），所以超时不是失败。
    codex 的 agent_session 常一直为空：兜底取终端标题（terminal_title_stripped）里最后一个 UUID。
    agy 同样为空：给了 since 和 brief_path（派发任务书之后）才兜底查 agy 会话记录目录。
    """
    step = '2 等 agent_session'
    for i in range(tries):
        agent = (_result(step, agent_get_cmd(name)).get('agent') or {})
        value = (agent.get('agent_session') or {}).get('value')
        if not value and ai.can(kind, 'title_sid'):
            found = ai.call(kind, 'title_sid', agent)
            if found:
                print(f'[open_line] {step}：会话号来自终端标题（agent={name}）', file=sys.stderr)
                return found
        if not value and since is not None and brief_path and ai.can(kind, 'new_session'):
            found = ai.call(kind, 'new_session', since, brief_path)
            if found:
                print(f'[open_line] {step}：会话号来自 {kind} 会话记录目录（agent={name}）', file=sys.stderr)
                return found
        if value:
            return value
        if i < tries - 1:
            sh.sleep(POLL_EVERY)
    return ''


def wait_ready(name, step='6 派发任务书'):
    """轮询 agent get 直到 interactive_ready=True 且不在 working/blocked，避免未就绪就发输入。"""
    last = {}
    for i in range(READY_TRIES):
        last = _result(step, agent_get_cmd(name)).get('agent') or {}
        status = last.get('agent_status')
        if last.get('interactive_ready') is True and status not in ('working', 'blocked'):
            return
        if i < READY_TRIES - 1:
            sh.sleep(READY_EVERY)
    status = last.get('agent_status')
    if status == 'blocked':
        raise StepError(step, f'{name} 处于 blocked 状态未就绪（可能有确认弹窗）')
    raise StepError(step, f'{name} 未就绪（interactive_ready={last.get("interactive_ready")}，status={status}）')


def rename_and_verify(pane, tab, kind, label, agent_name=''):
    """改 pane / tab / 会话内三处名，再读回核对；对不上抛错。"""
    step = '4 改名'
    if kind in SESSION_RENAME and agent_name:
        wait_ready(agent_name, step=step)
    for cmd in rename_cmds(pane, tab, kind, label):
        if cmd[1:3] == ['pane', 'send-keys']:
            sh.sleep(RENAME_ENTER_DELAY)
        _exec(step, cmd)
    pane_cmd, tab_cmd = verify_cmds(pane, tab)
    for i in range(POLL_TRIES):
        p = _result(step, pane_cmd).get('pane') or {}
        got = {'pane label': p.get('label'), 'tab label': (_result(step, tab_cmd).get('tab') or {}).get('label')}
        if kind in SESSION_RENAME:  # 会话内 /rename 异步生效，终端标题要等一会儿
            got['terminal_title'] = p.get('terminal_title_stripped')
        title_ok = kind not in SESSION_RENAME or label in (got['terminal_title'] or '')  # pi 标题带前后缀，只查包含
        if title_ok and all(v == label for k, v in got.items() if k != 'terminal_title'):
            return
        if i < POLL_TRIES - 1:
            sh.sleep(POLL_EVERY)
    raise StepError(step, f'读回名字不一致，期望「{label}」，实际 {got}')


def _squash(text):
    return ''.join((text or '').split())

def hooks_plan_cmds(pane, kind=None):
    """dry-run 展示用：问接入插件起会话前的清理步骤。"""
    return ai.call(kind, 'prepare_plan', pane, default=[]) if kind else []


def log_line(*parts):
    """写本功能的日志 .local/open_line.log（时间 + 各字段）；写不了不打断开线。"""
    path = os.path.join(sh.main_repo(), '.local', LOG_FILE)
    line = ' '.join([time.strftime('%Y-%m-%d %H:%M:%S'), *map(str, parts)])
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError as e:
        print(f'[open_line] 写日志失败（{path}）：{e}', file=sys.stderr)


def trust_hooks(pane, kind, step='6 派发任务书', tries=HOOKS_TRIES):
    """起会话前若接入插件声明了 prepare_pane（如清理审核面板），交由插件处理。"""
    if not ai.can(kind, 'prepare_pane'):
        return
    err = ai.call(kind, 'prepare_pane', pane, step, sh.run, sh.sleep, log_line, tries)
    if err:
        raise StepError(step, err)


def _prompt_stuck(box, text, brief_path):
    sbox = _squash(box)
    return bool(sbox) and (sbox == _squash(text) or _squash(brief_path) in sbox)


def _busy(screen):
    """agent 正在启动/思考（屏幕有「esc to interrupt」）：此时别抢按 Enter，等它自己提交。"""
    return BUSY_MARK in _squash(mirror_draft.ANSI.sub('', screen or '')).lower()


def _confirm_prompt(name, pane, text, brief_path, kind=''):
    """派发后读回确认：变 working 或输入框已空即完成；仍卡在输入框才补按 Enter，绝不重发文本。

    号池/高负载冷启动时 Codex 会先「Starting MCP servers」再提交任务书，输入框会短暂停留，
    所以按 PROMPT_CONFIRM_DELAYS 整体等约 14 秒，且忙时不按 Enter（Enter 会插进还没起完的回合）。
    """
    step, parser = '6 派发任务书', ai.fact(kind, 'input_text')
    enters = 0
    for attempt, delay in enumerate(PROMPT_CONFIRM_DELAYS):
        sh.sleep(delay)
        agent = _result(step, agent_get_cmd(name)).get('agent') or {}
        if agent.get('agent_status') in ('working', 'blocked'):
            return
        rc, screen, err = sh.run(['herdr', 'pane', 'read', pane, '--source', 'visible', '--ansi'])
        if rc != 0:
            print(f'[open_line] {step}：herdr pane read 退出 {rc}（pane={pane}）：{err.strip()[:120]}', file=sys.stderr)
        if parser:
            box = parser(screen) if rc == 0 else None
            if box == '' or (box is not None and not _prompt_stuck(box, text, brief_path)):
                return
            if box is None:
                if attempt == 0:
                    continue
                return
            if _busy(screen) or enters >= PROMPT_ENTER_RETRIES:
                continue  # 还在起 MCP/思考，或已按够次数：继续等，不判死
        else:
            plain = mirror_draft.ANSI.sub('', screen) if rc == 0 else ''
            if attempt >= 1 or _squash(brief_path) not in _squash(plain):
                return
        print(f'[open_line] {step}：任务书仍停在输入框，补按 Enter（第 {enters + 1} 次，agent={name}）', file=sys.stderr)
        _exec(step, ['herdr', 'pane', 'send-keys', pane, 'Enter'])
        enters += 1
    raise StepError(step, f'派发后任务书仍停在输入框，等约 {sum(PROMPT_CONFIRM_DELAYS):.1f} 秒、'
                           f'补按 {enters} 次 Enter 仍未提交')


def send_prompt(name, pane, brief_path, kind=''):
    step = '6 派发任务书'
    trust_hooks(pane, kind, step=step)  # Codex 的 hooks 审核面板会吞掉派发，先清掉
    wait_ready(name, step=step)
    cmd = prompt_cmds(name, pane, brief_path)[0]
    _exec(step, cmd)
    _confirm_prompt(name, pane, cmd[4], brief_path, kind)


def close_pane(pane):
    rc, _, err = sh.run(close_cmd(pane))
    return rc == 0, err.strip()
