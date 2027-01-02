"""一键开线：建 tab → 起 agent → 登台账 → 改名 → 写任务书 → 派发；第 3 步起任何一步失败整体回滚。
取不到 agent_session 不算失败：台账先不填，派发后再补登，仍取不到只给 warnings。

入口 skills/central-hub/scripts/open_line.py；外部命令都走 open_line_shell.run()。
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from tower_app import tasks
from tower_plugins.hub.dispatch import open_line_brief as brief
from tower_plugins.hub.dispatch import open_line_herdr as hd
from tower_plugins.hub.dispatch import open_line_shell as sh
from tower_plugins.hub.dispatch.open_line_shell import StepError


@dataclass
class Opts:
    hub: str
    title: str
    problem: str
    brief_file: str
    cwd: str
    workspace: str = 'w3J'
    kind: str = 'claude'
    model: str = ''
    effort: str = ''
    runtime: str = ''
    agent_name: str = ''
    quadrant: str = 'q2'
    company: str = ''
    cat: str = ''
    opened_by: str = ''
    dry_run: bool = False
    template: str = ''
    handoff_dir: str = ''
    role: str = 'lead'


class OpenLineFailed(Exception):
    def __init__(self, step, message, rolled_back):
        super().__init__(message)
        self.step, self.rolled_back = step, rolled_back


def slugify(title):
    """标题 → agent 名：取 ASCII 字母数字；纯中文标题回落 line-<哈希>。"""
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:30].strip('-')
    return slug or 'line-' + hashlib.md5(title.encode('utf-8')).hexdigest()[:6]


def validate(o):
    """开线前的零副作用检查；错误抛 ValueError（退出码 2）。"""
    if o.hub == 'work' and o.role != 'lead':
        raise ValueError('工作分类仅支持默认组长（--role lead），不支持 --role worker')
    if o.hub == 'work' and not (o.cat and o.company):
        raise ValueError('工作线必须带 --cat company|fix|general 和 --company（通用改进写「通用」）')
    if not o.runtime:
        raise ValueError(f'kind {o.kind} 不在台账运行时 {"/".join(tasks.RUNTIMES)} 内，请显式给 --runtime')
    if not Path(o.brief_file).is_file():
        raise ValueError(f'--brief-file 不存在：{o.brief_file}')
    brief.read_template(o.template or None)


def task_add_cmd(o, pane, agent, session):
    cmd = ['python3', os.path.join(sh.main_repo(), 'tower_app', 'tasks.py'), 'add', '--hub', o.hub,
           '--runtime', o.runtime, '--pane', pane, '--agent', agent,
           '--title', o.title, '--problem', o.problem, '--quadrant', o.quadrant]
    if session:  # 没取到就不传，之后派发完再补登
        cmd += ['--session', session]
    for flag, value in (('--repo', o.cwd), ('--cat', o.cat), ('--company', o.company), ('--opened-by', o.opened_by)):
        if value:
            cmd += [flag, value]
    return cmd


def task_session_cmd(task_id, session):
    return ['python3', os.path.join(sh.main_repo(), 'tower_app', 'tasks.py'), 'set', str(task_id), '--session', session]


def task_close_cmd(task_id):
    return ['python3', os.path.join(sh.main_repo(), 'tower_app', 'tasks.py'), 'set', str(task_id), '--state', 'closed']


def register_task(o, pane, agent, session):
    rc, out, err = sh.run(task_add_cmd(o, pane, agent, session))
    if rc != 0:
        raise StepError('3 登台账', f'tasks.py add 退出 {rc}：{(err or out).strip()[:200]}')
    try:
        return str(json.loads(out)['id'])
    except (ValueError, KeyError, TypeError):
        raise StepError('3 登台账', f'tasks.py add 输出里取不到 id：{out.strip()[:200]}')


def plan(o):
    """dry-run：按真实流程逐步列出将执行的命令（编号/pane 等未知值用占位符）。"""
    agent = o.agent_name or slugify(o.title)
    label = f'#<id> {o.title}'
    steps = [('1 建 tab', [hd.tab_create_cmd(o.workspace, o.cwd)]),
             ('2 起 agent', [hd.agent_start_cmd(agent, o.kind, '<pane>', o.model, o.effort)]),
             ('2 等 agent_session', [hd.agent_get_cmd(agent)]),
             ('3 登台账', [task_add_cmd(o, '<pane>', agent, '<session>')]),
             ('4 改名并读回', hd.rename_cmds('<pane>', '<tab>', o.kind, label) + hd.verify_cmds('<pane>', '<tab>')),
             ('5 写任务书', [['render', o.template or brief.TEMPLATE, '+', o.brief_file, '->',
                           os.path.join(o.handoff_dir or brief.handoff_dir(), f'任务书-<id>-{slugify(o.title)}.md')]]),
             ('6 清启动审核面板（无面板则跳过）', hd.hooks_plan_cmds('<pane>', o.kind)),
             ('6 派发任务书', hd.prompt_cmds(agent, '<pane>', '<任务书路径>')),
             ('6 派发后补登 session（起 agent 后没取到才做）', [hd.agent_get_cmd(agent), task_session_cmd('<id>', '<session>')])]
    return [f'[{name}] {" ".join(shlex.quote(a) for a in c)}' for name, cmds in steps for c in cmds]


def rollback(state):
    """第 1 步之后失败：关 pane、关台账、删任务书；返回做了什么的清单。"""
    done = []
    if state.get('pane'):
        ok, err = hd.close_pane(state['pane'])
        done.append(f'关 pane {state["pane"]}' if ok else f'关 pane {state["pane"]} 失败：{err}')
    if state.get('id'):
        rc, _, err = sh.run(task_close_cmd(state['id']))
        done.append(f'台账 #{state["id"]} 置 closed' if rc == 0 else f'台账 #{state["id"]} 置 closed 失败：{err.strip()}')
    if state.get('brief'):
        try:
            os.remove(state['brief'])
            done.append(f'删任务书 {state["brief"]}')
        except OSError:
            pass
    return done


def backfill_session(task_id, agent, kind='', since=None, brief_path=''):
    """派发后再等 agent_session 并补登台账；返回 (session, warnings)，任何失败只给警告，不回滚。"""
    try:
        session = hd.wait_session(agent, hd.SESSION_LATE_TRIES, kind, since, brief_path)
    except StepError as e:
        return '', [f'会话号未取到，台账 session 为空（herdr agent get 失败：{e}）']
    if not session:
        return '', ['会话号未取到，台账 session 为空']
    rc, out, err = sh.run(task_session_cmd(task_id, session))
    if rc != 0:
        return session, [f'取到会话号 {session}，但补登台账失败（tasks.py set 退出 {rc}：{(err or out).strip()[:200]}），台账 session 为空']
    return session, []


def open_line(o):
    """成功返回 dict（带 warnings 列表）；第 3 步起失败回滚后抛 OpenLineFailed（step / 已回滚清单）。"""
    validate(o)
    state, agent, warnings = {}, o.agent_name or slugify(o.title), []
    started = time.time()
    try:
        state['pane'], tab = hd.tab_create(o.workspace, o.cwd)
        hd.start_agent(agent, o.kind, state['pane'], o.model, o.effort)
        session = hd.wait_session(agent, hd.SESSION_EARLY_TRIES, o.kind)
        state['id'] = register_task(o, state['pane'], agent, session)
        label = f'#{state["id"]} {o.title}'
        hd.rename_and_verify(state['pane'], tab, o.kind, label, agent)
        body = Path(o.brief_file).read_text(encoding='utf-8')
        if o.hub == 'personal':
            if o.role == 'lead':
                body = ('> **【个人分类模式：组长只读出方案 + 执行者改码（覆盖上方「默认自己干」条款）】**\n'
                        '> 你是组长：先只读代码、定根因并在终端出 ≤40 行方案确认稿，**等用户在本会话拍板后**再派执行者改码（不开 worktree、不改仓库文件；用户原话明说「直接改」除外）。\n'
                        '> 获批后你负责派活、审 diff 与测试、收口自合，**不下场大块改码和反复跑测**；改码/写测/跑命令一律在同 tab `herdr pane split` 按 `dispatch_roles.py --hub personal` 起执行者干，'
                        '用完即 `herdr pane close`（仅单人自干配置或 ≤10 行极小改动可顺手改）。\n\n' + body)
            else:
                body = ('> **【个人分类模式：简单活直派执行者】**\n'
                        '> 本任务由你直接完成改码、验证与收口，无需另起子执行者 pane；若发现跨模块/根因不明/超出预期，停下写 `AWAITING:` 报卡点升级开组长线。\n\n' + body)
        state['brief'] = brief.write_brief(brief.read_template(o.template or None), o.cwd, label, body,
                                           slugify(o.title), state['id'], o.handoff_dir or None)
        hd.send_prompt(agent, state['pane'], state['brief'], o.kind)
    except StepError as e:
        raise OpenLineFailed(e.step, str(e), rollback(state))
    if not session:
        session, warnings = backfill_session(state['id'], agent, o.kind, started, state['brief'])
    return {'id': state['id'], 'pane': state['pane'], 'tab': tab, 'agent': agent, 'session': session,
            'brief': state['brief'], 'title': label, 'warnings': warnings}


def build_parser():
    ap = argparse.ArgumentParser(description='一键开线：建 tab、起 agent、登台账、改名、写任务书、派发；失败回滚。')
    ap.add_argument('--hub', choices=('personal', 'work'), required=True)
    ap.add_argument('--title', required=True, help='不带 #编号')
    ap.add_argument('--problem', required=True, help='台账 problem：目标/验收/范围')
    ap.add_argument('--brief-file', required=True, help='任务书正文文件，追加在模板头后')
    ap.add_argument('--cwd', default=sh.main_repo())
    ap.add_argument('--workspace', default='w3J')
    ap.add_argument('--role', choices=('lead', 'worker'), default='lead', help='取组长或执行者配置（个人线简单活传 worker 直派执行者）')
    for name in ('kind', 'model', 'effort', 'runtime'):
        ap.add_argument(f'--{name}', help='默认取 dispatch_roles.py 该分类对应角色配置')
    ap.add_argument('--agent-name', default='', help='默认由 title 生成')
    ap.add_argument('--quadrant', choices=tasks.QUADRANTS, default='q2')
    ap.add_argument('--company', default='')
    ap.add_argument('--cat', choices=tasks.CATS, default='')
    ap.add_argument('--opened-by', choices=tasks.BY_SOURCES, default='')
    ap.add_argument('--template', default='', help='任务书模板，默认 ~/.claude/handoff-template.md')
    ap.add_argument('--handoff-dir', default='', help='任务书目录，默认 <主仓库>/.local/handoff')
    ap.add_argument('--dry-run', action='store_true', help='只打印将执行的每一步，不执行')
    return ap


def fill_defaults(args, roles_loader):
    """显式参数优先；没给的字段取对应角色（lead/worker）配置。显式换了 kind 就不继承别种的 model/effort。"""
    role = getattr(args, 'role', 'lead') or 'lead'
    cfg = roles_loader(args.hub)[role] if roles_loader else {'kind': 'claude', 'model': '', 'effort': ''}
    kind = args.kind or cfg['kind']
    same = kind == cfg['kind']
    model = args.model if args.model is not None else (cfg['model'] if same else '')
    effort = args.effort if args.effort is not None else (cfg['effort'] if same else '')
    runtime = args.runtime or (kind if kind in tasks.RUNTIMES else '')
    return kind, model, effort, runtime


def main(argv=None, roles_loader=None):
    args = build_parser().parse_args(argv)
    kind, model, effort, runtime = fill_defaults(args, roles_loader)
    opts = Opts(hub=args.hub, title=args.title, problem=args.problem, brief_file=args.brief_file, cwd=args.cwd,
                workspace=args.workspace, kind=kind, model=model, effort=effort, runtime=runtime,
                agent_name=args.agent_name, quadrant=args.quadrant, company=args.company, cat=args.cat,
                opened_by=args.opened_by, dry_run=args.dry_run, template=args.template,
                handoff_dir=args.handoff_dir, role=args.role)
    try:
        if opts.dry_run:
            validate(opts)
            print('\n'.join(plan(opts)))
            return 0
        print(json.dumps(open_line(opts), ensure_ascii=False, indent=2))
        return 0
    except ValueError as e:
        print(f'没开线：{e}', file=sys.stderr)
        return 2
    except OpenLineFailed as e:
        print(f'开线失败，卡在第 {e.step} 步：{e}', file=sys.stderr)
        print('已回滚：' + ('；'.join(e.rolled_back) or '无需回滚'), file=sys.stderr)
        return 1
