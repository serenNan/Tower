"""公共 Mac CLI 与 Windows 私有控制协议。"""
import argparse
import json
import time


def _sha256(text):
    if len(text) != 64 or any(c not in '0123456789abcdef' for c in text):
        raise argparse.ArgumentTypeError('须为 64 位小写十六进制')
    return text


def build_parser():
    parser = argparse.ArgumentParser(description='受控远程测试')
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('status', 'gui', 'channel'):
        sub.add_parser(name)
    stop = sub.add_parser('stop')
    stop.add_argument('--reason', default='')
    stop.add_argument('--wait', type=float, default=5)
    actions = sub.add_parser('actions')
    actions.add_argument('--limit', type=int, default=10)
    result = sub.add_parser('result')
    result.add_argument('--request-id', required=True)
    attachment = sub.add_parser('attachment')
    attachment.add_argument('--request-id', required=True)
    attachment.add_argument('--name', required=True)
    attachment.add_argument('--page', required=True, type=int)
    enable = sub.add_parser('enable')  # Windows 侧受控置位；参数全白名单，无额度字段
    enable.add_argument('--grant-host', required=True, choices=['claude', 'codex', 'board'])
    enable.add_argument('--grant-age', required=True, type=float)
    enable.add_argument('--grant-sha', required=True, type=_sha256)
    gui = sub.choices['gui']
    gui.add_argument('--minimized', action='store_true')
    remote = sub.add_parser('remote')
    remote.add_argument('command', choices=['status', 'run', 'result', 'preflight', 'stop', 'actions',
                                            'install-plan', 'enable', 'disable'])
    remote.add_argument('test', nargs='?')
    remote.add_argument('--repo')
    remote.add_argument('--source', action='append', default=[])
    remote.add_argument('--config', action='append', default=[])
    remote.add_argument('--fixture', action='append', default=[])
    remote.add_argument('--timeout', type=int, default=300)
    remote.add_argument('--wait', action='store_true')
    remote.add_argument('--request-id')
    remote.add_argument('--reason', default='')
    return parser


def _main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.action == 'remote':
        value = mac(args, parser)
    elif args.action == 'gui':
        from .gui import main as gui
        gui(minimized=args.minimized)
        return 0
    elif args.action == 'channel':
        return _windows(args)
    else:
        value = _windows(args)
    print(json.dumps(value, ensure_ascii=False))
    if args.action in ('result', 'attachment'):
        return 0  # 查询成功与测试是否通过是两种退出语义
    return 0 if not isinstance(value, dict) or value.get('ok', True) or value.get('code') == 'accepted' else 1


def _windows(args):
    from .service import WindowsService
    from . import policy
    service = WindowsService(policy.TOOL_ROOT)
    if args.action == 'channel':
        from .wire import channel
        return channel(service)
    if args.action == 'attachment':
        value = service.attachment(args.request_id, args.name, args.page)
    elif args.action == 'result':
        value = service.result(args.request_id)
    elif args.action == 'stop':
        value = service.stop(reason=args.reason, wait=args.wait)
    elif args.action == 'actions':
        value = policy.actions(limit=max(1, min(args.limit, 50)))
    elif args.action == 'enable':
        value = service.remote_enable(args.grant_age, args.grant_host, args.grant_sha)
    else:
        value = service.status(git_heads=True)
    return value


def main(argv=None):
    import subprocess
    import sys
    try:
        return _main(argv)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'远程测试失败：{error}', file=sys.stderr)
        return 125


def mac(args, parser):
    from . import client
    if args.command in ('status', 'actions'):
        return getattr(client, args.command)()
    if args.command in ('enable', 'disable'):
        from . import chat_enable
        return chat_enable.enable() if args.command == 'enable' else chat_enable.disable(args.reason)
    if args.command == 'stop':
        return client.stop(args.reason)
    if args.command == 'install-plan':
        from .install_bundle import build
        return build()
    if args.command == 'preflight':
        if not args.repo or not args.test:
            parser.error('preflight 需要 --repo 和 test')
        from .preflight import inspect
        return inspect(args.repo, args.test)
    from .orchestrator import Manager
    manager = Manager()
    try:
        if args.command == 'result':
            if not args.request_id:
                parser.error('result 需要 --request-id')
            return manager.result(args.request_id, 5 if args.wait else 0)
        if not args.repo or not args.test or not args.wait:
            parser.error('run 需要显式 --repo、test 和 --wait；短命 CLI 不能持有后台 lease')
        deadline = time.monotonic() + args.timeout + 60  # 准备/重连30秒及远端收尾30秒
        value = manager.submit(args.repo, args.test, args.source, args.config, args.fixture,
                               args.timeout, args.request_id)
        return _wait_terminal(manager, value, deadline)
    finally:
        manager.close()


def _wait_terminal(manager, value, deadline):
    request_id = value.get('request_id')
    pending = {'accepted', 'transport_unknown'}
    while value.get('code') in pending:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {**value, 'request_id': request_id, 'code': 'transport_unknown',
                    'ok': False, 'ran': None, 'terminal': False, 'wait_deadline_reached': True,
                    'reason': 'CLI等待上限已到，保留原id，可稍后result补查真实终态'}
        started = time.monotonic()
        value = manager.result(request_id, wait=min(5, remaining))
        if value.get('code') in pending:
            # 异步恢复可能立即返回unknown；避免快速离线响应造成SSH热循环。
            pause = min(.1 - (time.monotonic() - started), deadline - time.monotonic())
            if pause > 0:
                time.sleep(pause)
    return value


if __name__ == '__main__':
    raise SystemExit(main())
