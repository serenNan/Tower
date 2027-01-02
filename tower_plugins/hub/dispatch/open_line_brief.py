"""一键开线的任务书：模板头（填真实编号）+ 调用者给的正文。"""
import os
from pathlib import Path

from tower_plugins.hub.dispatch.open_line_shell import StepError, main_repo

TEMPLATE = os.path.expanduser('~/.claude/handoff-template.md')


def read_template(path=None):
    """开线前预检：模板读得到且含 subagent（为 0 说明模板头漏了）。"""
    path = path or TEMPLATE
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError as e:
        raise ValueError(f'读不到任务书模板 {path}：{e}')
    if 'subagent' not in text:
        raise ValueError(f'任务书模板 {path} 里没有 subagent，模板头漏了')
    return text


def handoff_dir():
    return os.environ.get('TOWER_HANDOFF_DIR') or os.path.join(main_repo(), '.local', 'handoff')


def write_brief(template, repo, name, body, slug, task_id, out_dir=None):
    """渲染模板头 + 追加正文，写到 handoff 目录；返回绝对路径。必须在拿到真实编号之后调。"""
    step = '5 写任务书'
    head = template.replace('{{REPO}}', repo).replace('{{NAME}}', name)
    if head.count('subagent') < 1:
        raise StepError(step, '渲染后的模板头里没有 subagent，模板头漏了')
    out = Path(out_dir or handoff_dir()) / f'任务书-{task_id}-{slug}.md'
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(head.rstrip('\n') + '\n\n' + body, encoding='utf-8')
    except OSError as e:
        raise StepError(step, f'写 {out} 失败：{e}')
    return str(out)
