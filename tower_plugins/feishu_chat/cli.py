"""飞书消息查询与受控发送命令行入口：python3 -m tower_app.features.coordination.feishu.cli ..."""
import argparse
import json

from . import sender, service


def build_parser():
    parser = argparse.ArgumentParser(description='飞书消息查询与受控发送（官方 lark-cli 优先，发送必须确认）')
    parser.add_argument('--json', action='store_true', dest='as_json', help='输出原始 JSON')
    sub = parser.add_subparsers(dest='cmd')
    sub.add_parser('status', help='检查飞书命令行授权与桌面未读角标状态')
    ov = sub.add_parser('overview', help='查看未读红点与最近活跃会话')
    ov.add_argument('--limit', type=int, default=10)
    ch = sub.add_parser('chat', help='查看指定飞书会话的最新消息')
    ch.add_argument('target', help='会话名或 chat_id')
    ch.add_argument('--limit', type=int, default=10)
    se = sub.add_parser('search', help='按关键词搜索飞书消息')
    se.add_argument('query', help='搜索关键词')
    se.add_argument('--limit', type=int, default=10)
    for name, help_text in (('send', '给指定飞书群或人发送文本消息（须加 --confirm 才实际发送）'),
                            ('reply', '回复指定飞书消息（须加 --confirm 才实际发送）')):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument('target', help='会话名 / chat_id / user_id（reply 填 om_ 消息编号）')
        sp.add_argument('text', help='要发送的正文内容')
        sp.add_argument('--as', dest='identity', choices=('user', 'bot'), default='user')
        sp.add_argument('--confirm', action='store_true', help='显式确认发送')
        sp.add_argument('--dry-run', action='store_true', help='演练模式，不实际发出')
    return parser


def _handle_send(args):
    prep = sender.prepare_send(args.target, args.text, identity=args.identity, reply=(args.cmd == 'reply'))
    if not prep.get('ok'):
        return prep, 1
    if not args.confirm and not args.dry_run:
        return prep, 2
    sent = sender.execute_send(
        target_kind=prep['target_kind'],
        target_id=prep['target_id'],
        text=prep['text'],
        idempotency_key=prep['idempotency_key'],
        identity=prep['identity'],
        confirmed=bool(args.confirm),
        dry_run=bool(args.dry_run),
    )
    sent['name'] = prep['name']
    return sent, (0 if sent.get('ok') else 1)


def main(argv=None):
    args = build_parser().parse_args(argv)
    cmd = args.cmd or 'overview'
    if cmd in ('send', 'reply'):
        result, code = _handle_send(args)
        if args.as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif code == 2:
            print(result['confirm_prompt'])
        elif result.get('ok'):
            prefix = '演练通过（未实际发出）' if result.get('dry_run') else '已发送给飞书'
            print(f'{prefix}「{result.get("name", "")}」')
        else:
            print(result.get('error') or '飞书发送失败')
        return code
    if cmd == 'status':
        result = service.status()
    elif cmd == 'chat':
        result = service.chat_messages(args.target, limit=args.limit)
    elif cmd == 'search':
        result = service.search_messages(args.query, limit=args.limit)
    else:
        result = service.overview(limit=getattr(args, 'limit', 10))
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(service.format_spoken(result))
    return 0 if result.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
