"""微信只读查询命令行入口：python3 -m tower_app.features.coordination.wechat.cli ..."""
import argparse
import json

from . import reader


def build_parser():
    parser = argparse.ArgumentParser(description='微信安全只读查询（程序坞未读角标 + 后台本地 Vision 识字）')
    parser.add_argument('--json', action='store_true', dest='as_json', help='输出原始 JSON')
    sub = parser.add_subparsers(dest='cmd')
    sub.add_parser('status', help='检查微信未读角标与窗口状态')
    ov = sub.add_parser('overview', help='查看微信未读角标与当前窗口可见内容')
    ov.add_argument('--limit', type=int, default=12)
    se = sub.add_parser('search', help='在微信当前可见窗口内容中筛选关键词')
    se.add_argument('query', help='关键词或联系人名')
    se.add_argument('--limit', type=int, default=12)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    cmd = args.cmd or 'overview'
    if cmd == 'status':
        result = reader.status()
    elif cmd == 'search':
        result = reader.overview(query=args.query, limit=args.limit)
    else:
        result = reader.overview(limit=getattr(args, 'limit', 12))
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(reader.format_spoken(result))
    return 0 if result.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
