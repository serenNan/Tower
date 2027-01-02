"""固定交接提示词与一次性注入；发送交接报告由来源会话自己做。"""
import shlex
import sys
import time
from pathlib import Path

import tower_plugins.parking.park_lock as park_lock
import tower_plugins.parking.park_store as ps
from tower_plugins.parking.park_submit import body_path, receipt_cli

_REPO = Path(str(Path(__file__).resolve().parents[2]).split('/.claude/worktrees/')[0])  # 主仓库根


def _report_method(origin, park_id, generation):
    parent = origin['parent_session']
    if origin['runtime'] == origin.get('parent_runtime') == 'claude':
        method = f'先 ListAgents 按完整 SID {parent} 找到名字，再用原生 SendMessage 发给该名字'
    else:
        method = f'tower MCP send_message，to={parent}（完整 SID）'
    if origin['runtime'] == 'claude':
        fallback = shlex.join(['python3', str(_REPO / 'bin/msg.py'), 'send',
                               parent, '<完整报告正文>', '--key',
                               f'park:{park_id}:{generation}:<正文SHA256>'])
        method += f'；若没有 MCP，可用 {fallback}（替换报告正文与正文SHA256，保持真实调用方身份）'
    return method


def text(park_id):
    meta, _, doc = ps.load(park_id)
    origin = meta['origin']
    cli = receipt_cli()
    command = shlex.join([sys.executable, str(cli), 'submit', '--park-id', park_id,
                          '--generation', meta['generation'], '--body-file', str(body_path(park_id))])
    again = 'submit 返回的 continue_command（已绑定 generation 与 body_sha256，逐字转发）'
    parent = origin.get('parent_session')
    method = _report_method(origin, park_id, meta['generation']) if parent else ''
    report = (f'提交成功后你自己用 {method} 上报真实上级 {parent}。'
              f'报告含原标题 {meta["task"]["title"]!r}、park_id={park_id}、generation={meta["generation"]}、'
              f'交接路径 {doc}、submit 返回的正文 SHA256、完成/阻塞摘要。'
              f'请上级读文档后在非源 pane 执行：{again}。'
              f'idempotency_key=park:{park_id}:{meta["generation"]}:<正文SHA256>；'
              'submitted 不是已读或确认，unknown 禁止自动重发。'
              if parent else '上级=用户；提交成功后在终端报告交接路径和 /parking 等用户“确认并关闭”，不要编造收件人或向总管代发。')
    if not parent and meta.get('approval_note'):
        report = f'{meta["approval_note"]}。' + report
    return (f'用户已确认停放本会话（{park_id}，代次 {meta["generation"]}）。'
            f'请你自己写交接正文到 {body_path(park_id)}（UTF-8，非空，最多64KB）。'
            '正文写清：目标、已完成、未完成/阻塞、Git分支/worktree/未提交与未合情况、测试证据、待拍事项、下一步。'
            '不要占位，不写元信息，不直接改 handover.md，不自行确认、关窗或释放编号。'
            f'写好运行：{command}\n{report}\n'
            '只有 submit 成功才上报；失败请修正正文并重试。报告后结束本轮，等待系统重核 idle。')


def inject(park_id):
    import tower_app.features.sessions.session_panes as park_resume_panes
    import tower_plugins.parking.park_service as park_service
    try:
        with park_lock.operation(park_id):
            job = ps.read_job(park_id)
            previous = job.get('injection') or {}
            if previous:
                return {'deferred': True, 'waiting_for': 'child', 'reason': '提示词已注入或结果不确定，等待核实/提交'}
            meta = ps.load(park_id)[0]
            # 发命令前先落盘；命令结果丢失也不自动重复注入。
            job.update(injection={'state': 'unknown', 'generation': meta['generation']},
                       submit_deadline=time.time() + 600, waiting_for='child')
            ps.write_job(park_id, job)
            try:
                park_resume_panes.prompt(meta['origin']['pane'], text(park_id))
            except Exception as exc:
                raise park_service.StepFailed(f'提示词注入结果不确定，不自动重发：{exc}') from exc
            job['injection']['state'] = 'sent'
            ps.write_job(park_id, job)
            return {'deferred': True, 'waiting_for': 'child', 'reason': '等来源会话提交交接正文'}
    except ValueError as exc:
        raise park_service.StepFailed(str(exc)) from exc
