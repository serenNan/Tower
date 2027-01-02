#!/usr/bin/env python3
"""handover_cli.py — 一键接管的薄脚本入口，只有两个子命令。

    submit   --id <uuid> --generation <gen> --body-file <path>   旧会话写完交接正文后自己执行
    continue --id <uuid>                                         后台接管执行器（由 submit 另起进程调用）
    resume   --id <uuid>                                         同作业原地续跑（执行者死掉的遗留作业）
    unlock   --id <uuid>                                         安全解锁僵尸作业（没起新会话、没迁移）
    stuck                                                       列出卡在中间态且没人管的作业

为什么拆成两个：submit 由**被接管的旧会话自己**跑，跑完这一轮它就结束了；真正的接管
（起新会话、核回执、迁移、关旧窗）必须在一个独立的进程会话里跑，否则旧窗口一关，后台
执行者会被 SIGHUP 带走，留下迁了一半的状态。submit 用 start_new_session 拉起 continue，
自己立刻返回，交接正文与代次都已落盘。

只做参数解析与退出码，业务逻辑全在 tower_app/features/sessions/handover/ 里。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tower_plugins.handover.handover_initiate as initiate  # noqa: E402
import tower_plugins.handover.handover_owner as owner  # noqa: E402
import tower_plugins.handover.handover_runner as runner  # noqa: E402
import tower_plugins.handover.handover_store as store  # noqa: E402


def _submit(args):
    got = runner.submit_body(args.id, args.generation, args.body_file, spawn=not args.no_spawn)
    print(json.dumps(got, ensure_ascii=False))
    return 0


def _continue(args):
    try:
        job = runner.run_takeover(args.id)
    except runner.Failed as exc:
        print(json.dumps({'id': args.id, 'status': 'failed', 'reason': str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({'id': args.id, 'status': job.get('state'), 'new_pane': job.get('new_pane'),
                      'new_url': job.get('new_url')}, ensure_ascii=False))
    return 0


def _resume(args):
    code, got = initiate.resume(args.id)
    print(json.dumps(got, ensure_ascii=False))
    return 0 if code in (200, 202) else 1


def _unlock(args):
    code, got = initiate.unlock(args.id)
    print(json.dumps(got, ensure_ascii=False))
    return 0 if code == 200 else 1


def _stuck_rows():
    """卡住且没人管的作业一行一条：中间态看心跳，废弃的等正文也列（否则无从发现）。"""
    return [{'id': job.get('id'), 'state': job.get('state'), 'old_pane': job.get('old_pane'),
             'new_pane': job.get('new_pane'), 'resumed': int(job.get('resumed') or 0),
             'reason': job.get('reason') or '',
             'can_unlock': not store.unlock_refusal(job)}
            for job in store.list_jobs() if store.recoverable(job)]


def _stuck(_args):
    print(json.dumps(_stuck_rows(), ensure_ascii=False))
    return 0


def _bind_bookkeeper(args):
    done = owner.ask('handover.bind', args.pane, args.session)
    if done is None:
        print('没有插件管这件事（管家没装）', file=sys.stderr)
        return 1
    print(json.dumps(done, ensure_ascii=False))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='handover_cli.py')
    sub = p.add_subparsers(dest='cmd', required=True)
    sp = sub.add_parser('submit', help='提交交接正文并另起后台接管进程')
    sp.add_argument('--id', required=True)
    sp.add_argument('--generation', required=True)
    sp.add_argument('--body-file', required=True)
    sp.add_argument('--no-spawn', action='store_true',
                    help='只落盘不拉后台接管进程（调试/手动继续）')
    sp.set_defaults(func=_submit)
    sp = sub.add_parser('continue', help='后台接管执行器（由 submit 拉起，可断点续跑）')
    sp.add_argument('--id', required=True)
    sp.set_defaults(func=_continue)
    sp = sub.add_parser('resume', help='同作业原地续跑，不新开作业、不重换代次')
    sp.add_argument('--id', required=True)
    sp.set_defaults(func=_resume)
    sp = sub.add_parser('unlock', help='安全解锁：只放行没起新会话、没迁移过的僵尸作业')
    sp.add_argument('--id', required=True)
    sp.set_defaults(func=_unlock)
    sp = sub.add_parser('stuck', help='列出卡在中间态且没人管的作业')
    sp.set_defaults(func=_stuck)
    sp = sub.add_parser('bind-bookkeeper', help='指定记账会话，与接管迁移共用绑定锁')
    sp.add_argument('--pane', required=True)
    sp.add_argument('--session', required=True)
    sp.set_defaults(func=_bind_bookkeeper)
    args = p.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError, owner.Refused) as exc:
        store.log('cli.failed', run=getattr(args, 'id', ''), cmd=args.cmd, error=str(exc)[:200])
        print(json.dumps({'id': getattr(args, 'id', ''), 'status': 'failed', 'reason': str(exc)},
                         ensure_ascii=False))
        return 1


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
