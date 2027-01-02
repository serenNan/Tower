"""给机器人自己用的命令：提议规矩、记笔记、删笔记。没有「直接加规矩」，那要用户点。"""
import argparse
import os
import sys
import uuid

from . import memo, store


def _numbers(value):
    try:
        return [int(x) for x in value.replace("，", ",").split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("编号写成 3,5 这样") from None


def _parser():
    p = argparse.ArgumentParser(prog="bot_memo.py", description="机器人的规矩和笔记")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help="看现在的规矩和笔记")
    sub.add_parser("ask", help="提议一条规矩，等用户确认").add_argument("text")
    one = sub.add_parser("note", help="自己记一条笔记")
    one.add_argument("text")
    one.add_argument("--why", required=True, choices=list(memo.WHY), help="被用户纠正，或同一个坑又踩了一次")
    one.add_argument("--merge", type=_numbers, default=[], help="这条合并掉哪几条旧笔记，如 3,5")
    sub.add_parser("drop", help="删掉自己的一条笔记").add_argument("n", type=int)
    return p


def _show(data):
    for title, rows in (("用户定的规矩", data["rules"]), ("等用户确认", data["asks"]), ("你自己记的笔记", data["notes"])):
        print(f"{title}（{len(rows)}）")
        for r in rows:
            print(f"  [{r['n']}] {r['text']}")


def main(argv=None):
    args = _parser().parse_args(argv)
    bot = memo.who((os.environ.get("HERDR_PANE_ID") or "").strip())
    if not bot:
        print("这个窗口不是机器人，没有规矩和笔记", file=sys.stderr)
        return 1
    run_id = uuid.uuid4().hex[:8]
    try:
        if args.cmd == "show":
            _show(memo.read(bot["id"]))
            return 0
        if args.cmd == "ask":
            memo.ask(bot["id"], args.text)
            said = "已经提给用户，他点「记下」才算规矩，现在还不算"
        elif args.cmd == "note":
            memo.note(bot["id"], args.text, args.why, args.merge)
            said = "记下了"
        else:
            memo.drop(bot["id"], args.n)
            said = "删掉了"
    except (ValueError, OSError) as error:
        store.log_event(run_id, f"memo-{args.cmd}", f"id={bot['id']} {type(error).__name__}:{str(error)[:80]}", ok=False)
        print(f"没办成：{error}", file=sys.stderr)
        return 1
    store.log_event(run_id, f"memo-{args.cmd}", f"id={bot['id']}")
    print(said)
    return 0
