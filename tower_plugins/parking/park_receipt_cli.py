#!/usr/bin/env python3
"""停车回执与收尾的唯一入口（ready / continue / resume / accept）。

顺序上只有一个事实：**台账 CAS 成功才算恢复收尾成功**。所以 accept 先把台账写了，
台账非零就什么都不留（保号、保文档、可原地重试），台账成功才写作业文件并返回 ok。

  park_receipt_cli.py ready    --park-id UUID --generation G --doc 路径 --sha256 64位 [--session SID]
  park_receipt_cli.py continue --park-id UUID          # 上级定稿后自动走完 校验→保号→关窗→释放
  park_receipt_cli.py resume   --park-id UUID [--resume-generation R]   # 真建 pane→分号→起会话→accept
  park_receipt_cli.py accept   --park-id UUID --generation G --resume-generation R --new-pane P
                               --new-session S --task N --doc 路径 --sha256 64位

不需要用户手拼参数：页面上点了「停放」，上级收到的那条消息里带着可以直接粘的 `ready` 和 `continue`
命令（由 `park_route.request_args` 生成，路径与参数都已填好）。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import argparse
import json
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/central-hub/scripts"))

import tower_plugins.parking.park_chain as park_chain
import tower_plugins.parking.park_ledger as park_ledger
import tower_app.features.sessions.session_live as park_live
import tower_plugins.parking.park_receipt as park_receipt
import tower_plugins.parking.park_resume_chain as park_resume_chain
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as park_store

HERE = Path(__file__).resolve().parents[2]  # 当前这份代码所在的根（worktree 里就是 worktree）


def _tasks_py():
    """台账唯一写入口。必须指当前这份代码里的 tasks.py，不许跳主树旧代码（那里没有 park-* 子命令）。"""
    local = HERE / 'tower_app' / 'tasks.py'
    if local.is_file():
        return local
    return park_store.repo_root() / 'tower_app' / 'tasks.py'


def _run_tasks(*argv, timeout=60):
    """跑一条 tasks.py 子命令 -> (returncode, stdout, stderr)。不抛异常，让调用方决定失败怎么办。"""
    try:
        got = subprocess.run([sys.executable, str(_tasks_py()), *argv],
                             capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, '', f'台账命令跑不起来：{e}'
    return got.returncode, (got.stdout or ''), (got.stderr or '')


def _task_of(task_id):
    """任务行：走 tasks.py get 这个既有只读入口；查不到返回 None（不当成「存在」）。"""
    code, out, _err = _run_tasks('get', str(task_id))
    if code:
        return None
    try:
        got = json.loads(out)
    except ValueError:
        return None
    return got if isinstance(got, dict) and got.get('id') is not None else None


def _pane_exists(pane):
    return park_live.pane_exists(pane)


def _pane_session(pane):
    return park_live.pane_agent(pane).get('session') or ''


def _ledger_resume(park_id):
    """台账里这条停放已绑定的恢复代次与在途资源（读法与恢复链共用 park_ledger，不各读一套）。"""
    resume = park_ledger.resume_of(park_id)
    return str(resume.get('generation') or ''), resume


def _sync_job(park_id, restored, doc='', doc_sha=''):
    """把「台账已收尾」同步进作业文件 -> (同步成功?, 警告)。

    台账是权威：写不进去不算恢复失败，但**不许声称全部收尾成功**——回一个同步警告，
    下次再跑 accept 会自动补（作业文件缺 restored 就补齐）。
    """
    job = park_store.read_job(park_id)
    held = job.get('restored') if isinstance(job.get('restored'), dict) else {}
    same = all(str(held.get(k)) == str(restored.get(k)) for k in
               ('task_id', 'pane', 'session', 'resume_generation'))
    if same and str(job.get('status') or '') == 'restored' and not job.get('sync_warning'):
        return True, ''
    patch = {'status': 'restored', 'restored': dict(restored), 'sync_warning': ''}
    if doc:
        patch['doc'] = dict(job.get('doc') or {}, sha256=str(doc_sha or ''), path=str(doc))
    try:
        park_service.mark(park_id, **patch)
        return True, ''
    except Exception as e:  # 作业文件写不了：台账已成功，只能报警告并允许重试
        warn = f'台账已收尾，但作业文件没同步（可重试）：{e}'
        try:
            merged = dict(job, **dict(patch, sync_warning=warn))
            park_store.write_job(park_id, merged)
            return True, ''
        except Exception as e2:
            return False, f'{warn}；重写也失败：{e2}'


def _print(got):
    print(json.dumps(got, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if got.get('verdict') == 'ok' else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    submit = sub.add_parser('submit', help='来源会话提交正文')
    submit.add_argument('--park-id', required=True)
    submit.add_argument('--body-file', required=True)
    submit.add_argument('--generation', default='')
    r = sub.add_parser('ready', help='上级定稿交接文档后登记（只接受真实上级这一次回执）')
    r.add_argument('--park-id', required=True)
    r.add_argument('--generation', required=True)
    r.add_argument('--stage', default='doc')
    r.add_argument('--doc', required=True, help='必须就是这条停放的 handover.md')
    r.add_argument('--sha256', required=True)
    r.add_argument('--session', default='', help='真实上级的会话 id，必须等于记录里的 parent_session')
    c = sub.add_parser('continue', help='定稿之后继续：校验→保号→关窗复核→释放编号（不能在自身窗口跑）')
    c.add_argument('--park-id', required=True)
    c.add_argument('--generation', default='')
    c.add_argument('--body-sha256', default='')
    c.add_argument('--wait', action='store_true',
                   help='后台等待：会话交完交接书（回执落盘）再自己确认真跑 continue')
    s = sub.add_parser('resume', help='恢复：先绑代次→建新 pane→分新号→起会话→accept→resolved')
    s.add_argument('--park-id', required=True)
    s.add_argument('--resume-generation', default='')
    a = sub.add_parser('accept', help='恢复收尾：台账 CAS 成功后才算收尾')
    a.add_argument('--park-id', required=True)
    a.add_argument('--generation', required=True)
    a.add_argument('--resume-generation', required=True)
    a.add_argument('--new-pane', required=True)
    a.add_argument('--new-session', required=True)
    a.add_argument('--task', default=None)
    a.add_argument('--doc', required=True)
    a.add_argument('--sha256', required=True)
    args = ap.parse_args(argv)

    if args.cmd == 'submit':
        import tower_plugins.parking.park_submit as park_submit
        return _print(park_submit.submit(args.park_id, args.body_file, args.generation))
    if args.cmd == 'continue':
        if args.wait:
            return _continue_waiting(args.park_id, args.generation, args.body_sha256)
        return _continue(args.park_id, args.generation, args.body_sha256)
    if args.cmd == 'ready':
        return _print(park_receipt.ready(args.park_id, args.generation, args.stage, args.sha256,
                                         session=args.session, doc=args.doc))
    if args.cmd == 'resume':
        try:
            return _print(park_resume_chain.resume_park(args.park_id, args.resume_generation))
        except park_resume_chain.Refused as e:
            return _print({'verdict': 'refuse', 'reason': str(e)})
    return _accept(args)


def _continue_waiting(park_id, generation='', body_sha=''):
    """总管发起的停放：先等子会话交接书落盘，再走与 continue 相同的确认+收尾。

    等不到（超时/作业已结束）就只回一句未继续，不打印许可、不放号。
    """
    import tower_plugins.parking.park_auto as park_auto
    if not park_auto.wait(park_id, timeout=park_auto.WAIT_TIMEOUT):
        return _print({'verdict': 'refuse', 'reason': '会话还没交交接书，或这条停放已结束，未继续'})
    return _continue(park_id, generation, body_sha)


def _continue(park_id, generation='', body_sha=''):
    import tower_plugins.parking.park_confirmation as park_confirmation
    import tower_plugins.parking.park_lock as park_lock
    try:
        with park_lock.operation(park_id):
            meta, body, _ = park_store.load(park_id)
            if generation or body_sha:
                got = park_confirmation.confirm(park_id, generation, body_sha)
            else:
                # 兼容 ready 后的旧命令；裸 continue 绝不能确认尚未审读的新正文。
                import tower_plugins.parking.park_auth as park_auth
                park_auth.manager(meta)
                park_confirmation.verified(meta, park_store.read_job(park_id), body)
                got = {'verdict': 'ok'}
            if got.get('verdict') != 'ok':
                return _print(got)
            got = park_chain.continue_park(park_id)
            return _print({'verdict': 'ok' if got.get('status') == 'parked' else 'refuse', **got})
    except (OSError, ValueError) as exc:
        return _print({'verdict': 'refuse', 'reason': str(exc)})


def _accept(args):
    """恢复收尾：台账 CAS 优先，台账不过一律不算成功（不留 restored、不留成功回执）。

    台账里已经有 restored（CAS 成功过）时不再报「已用过别的回执」就收工：先核对是不是
    同一份回执，然后把作业文件补齐——否则 mark 崩过一次这条就永远补不上收尾状态。
    """
    meta = park_store.load(args.park_id)[0]
    if meta['task'].get('numberless'):
        return _accept_numberless(args, meta)
    if args.task is None:
        return _print({'verdict': 'refuse', 'reason': '编号来源缺新任务编号'})
    bound, resume = _ledger_resume(args.park_id)
    if not bound:  # 台账没绑代次就不许收尾：代次必须在建新窗口之前写进台账
        return _print({'verdict': 'refuse',
                       'reason': '台账里没有这条停放的恢复代次（还没登记恢复请求）'})
    restored = park_ledger.restored_of(args.park_id)
    if restored:
        same = (str(restored.get('task_id')) == str(args.task) and restored.get('pane') == args.new_pane
                and str(restored.get('resume_generation')) == str(args.resume_generation))
        if not same:
            return _print({'verdict': 'refuse', 'reason': '台账里这条停车已用别的回执收尾过'})
        ok, warn = _sync_job(args.park_id, restored, args.doc, args.sha256)
        got = {'verdict': 'ok', 'idempotent': True, 'restored': restored,
               'job_repaired': bool(ok)}
        if warn:
            got['sync_warning'] = warn
        return _print(got)
    got = park_receipt.accept(args.park_id, args.generation, args.resume_generation, args.new_pane,
                              args.new_session, args.task, args.doc, args.sha256,
                              pane_exists=_pane_exists, pane_session=_pane_session,
                              task_of=_task_of, ledger_resume=bound)
    if got.get('verdict') != 'ok':
        return _print(got)
    # 台账 CAS：成功才算收尾；非零就把作业文件留在可重试状态
    code, out, err = _run_tasks('park-resolved', '--park-id', args.park_id,
                               '--resume-generation', args.resume_generation,
                               '--new-pane', args.new_pane, '--new-session', args.new_session,
                               '--task', str(args.task))
    if code:
        return _print({'verdict': 'refuse',
                       'reason': '台账没写成（恢复未收尾，可原地重试，不会占新号）：'
                                 + (err or out).strip()[:300]})
    authority = park_ledger.restored_of(args.park_id) or got.get('restored') or {}
    ok, warn = _sync_job(args.park_id, authority, args.doc, args.sha256)
    out_got = dict(got, restored=authority, job_repaired=bool(ok))
    if warn:
        out_got['sync_warning'] = warn
    return _print(out_got)


def _accept_numberless(args, meta):
    import tower_plugins.parking.park_lock as park_lock
    with park_lock.operation(args.park_id):
        job = park_store.read_job(args.park_id)
        if args.task is not None:
            return _print({'verdict': 'refuse', 'reason': '无编号来源不能改为编号任务'})
        got = park_receipt.accept(args.park_id, args.generation, args.resume_generation,
               args.new_pane, args.new_session, None, args.doc, args.sha256,
               pane_exists=_pane_exists, pane_session=_pane_session,
               ledger_resume=str((job.get('resume') or {}).get('generation') or ''))
        if got.get('verdict') == 'ok':
            _sync_job(args.park_id, got['restored'], args.doc, args.sha256)
        return _print(got)


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
