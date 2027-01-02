"""向旧会话注入一次性交接提示词：让旧会话自己写交接正文再提交，系统另起后台进程接管。

为什么旧会话自己写、自己提交：交接正文只有它自己知道（在途判断、未提交改动、待拍事项），
系统替它编就是假的。所以这里只注入一段固定提示词，正文由旧会话写盘后调 handover_cli submit。

注入纪律：**先把「已注入/结果不确定」落盘，再发命令**。命令结果丢了也不会重复注入——
重复注入会让同一条会话写两遍正文，第二次提交会把代次推到新的一轮，接管方认的 ACK 就对不上了。
"""
import shlex
import sys
from pathlib import Path

import tower_plugins.handover.handover_store as store

_CLI = Path(__file__).resolve().parents[2] / 'skills/central-hub/scripts/handover_cli.py'

COMMON = ('正文写清：目标、已完成、未完成/阻塞、Git 分支/worktree/未提交与未合情况、测试证据、'
          '待拍事项、下一步。不要占位，不写元信息，不要直接改 handover.md，'
          '不自行迁移、不自行关窗。')
HUB = ('你是总管，正文按三段写：一、已闭环（已办完并核过的）；二、等用户拍板（谁在等、等什么、'
       '建议选哪个）；三、在跑会话（pane、干什么、还差什么）。三段都要写，空的写「无」。')


def submit_command(handover_id, generation):
    """旧会话要逐字执行的那条命令（正文写在 body.md）。"""
    return shlex.join([sys.executable, str(_CLI), 'submit', '--id', str(handover_id),
                       '--generation', str(generation), '--body-file', str(store.body_path(handover_id))])


def text(handover_id):
    """固定提示词：读作业元信息拼一段，不掺用户消息正文。"""
    job = store.read_job(handover_id)
    generation = str(job.get('generation') or '')
    if not generation:
        raise ValueError('接管作业缺代次，不能注入提示词')
    is_hub = bool((job.get('task') or {}).get('is_hub') or job.get('is_hub'))
    body = HUB if is_hub else COMMON
    return (f'这个会话即将被一键接管（接管标识 {handover_id}，代次 {generation}）。'
            f'请你自己写交接正文到 {store.body_path(handover_id)}（UTF-8，非空，最多 64KB）。'
            f'{body}'
            f'写好运行：{submit_command(handover_id, generation)}\n'
            '提交成功后系统会在后台另起一个新会话读同一份交接，期间不要再改动正文、不要再提交一次。'
            '若提交失败，修正正文后重试；不要自己开新窗口、不要自己关窗。提交完结束本轮。')


def inject(handover_id):
    """注入一次 -> {ok, deferred, reason}；已注入过就原样返回，不重发。"""
    from tower_app.features.sessions import session_panes as park_resume_panes
    with store.operation(handover_id):
        job = store.read_job(handover_id)
        if job.get('injection'):
            return {'ok': True, 'deferred': True, 'reason': '提示词已注入或结果不确定，等待提交'}
        old_pane = str(job.get('old_pane') or '')
        if not old_pane:
            raise ValueError('接管作业缺旧窗口，不能注入提示词')
        prompt = text(handover_id)
        store.update_job(handover_id, injection={'state': 'unknown', 'at': store.now()})
        store.log('prompt.inject', run=handover_id, pane=old_pane)
        try:
            park_resume_panes.prompt(old_pane, prompt)
        except Exception as exc:
            store.log('prompt.inject_failed', run=handover_id, pane=old_pane, error=str(exc)[:160])
            raise ValueError(f'提示词注入结果不确定，不自动重发：{exc}') from exc
        store.update_job(handover_id, injection={'state': 'sent', 'at': store.now()})
        return {'ok': True, 'deferred': True, 'reason': '等旧会话提交交接正文'}
