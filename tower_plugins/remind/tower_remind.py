"""跨项目设置 Tower 持久提醒；直接复用网页提醒的存储和会话解析。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import argparse
import datetime as dt
import time

import tower_plugins.remind.mirror_remind_api as api
import tower_plugins.remind.mirror_remind_store as store
from tower_plugins.remind.remind_when import parse_time


def _attachment(item):
    if not item.get("pane"):
        return "不挂会话"
    label = f'#{item["task"]}' if item.get("task") else item.get("name") or item["pane"]
    return f"挂 {label} 会话"


def _create(when, notes, no_pane, now):
    note = " ".join(" ".join(notes).split())
    if not 0 < len(note) <= 500:
        raise ValueError("备注须为 1 到 500 字的一句话")
    at = parse_time(when, now)
    pid = "" if no_pane else os.environ.get("HERDR_PANE_ID", "")
    if pid and not api.PANE.fullmatch(pid):
        raise ValueError("当前会话编号无效；可用 --no-pane 不挂会话")
    pane = {} if no_pane else api._pane(pid)
    if pane is None:
        raise ValueError("找不到当前会话；可用 --no-pane 不挂会话")
    item = store.create(note, at, pane, now=now)
    stamp = dt.datetime.fromtimestamp(item["at"]).strftime("%m-%d %H:%M")
    print(f'已设：{stamp} 提醒「{item["text"]}」，{_attachment(item)}；Tower 待办页可改')


def _list(now):
    rows = sorted(store.refresh(now), key=lambda row: row["at"])
    if not rows:
        print("没有未完成提醒")
    for item in rows:
        stamp = dt.datetime.fromtimestamp(item["at"]).strftime("%m-%d %H:%M")
        print(f'{item["id"]}  {stamp} 提醒「{item["text"]}」，{_attachment(item)}')


def main(argv=None, now=None):
    parser = argparse.ArgumentParser(description="设置 Tower 持久提醒（按本地时间）")
    parser.add_argument("when", help="30m / 1h / 2h30m / 17:30 / 明早9点 / 'tomorrow 09:00' / '10-24 09:00' / list / cancel")
    parser.add_argument("notes", nargs="*", help="提醒备注；cancel 时为 list 显示的完整 id")
    parser.add_argument("--no-pane", action="store_true", help="不关联 HERDR_PANE_ID 指定的会话")
    args = parser.parse_args(argv)
    now = time.time() if now is None else now
    try:
        if args.when == "list":
            if args.notes:
                raise ValueError("用法：tower_remind.py list")
            _list(now)
        elif args.when == "cancel":
            if len(args.notes) != 1:
                raise ValueError("用法：tower_remind.py cancel <id>（先 list 查看 id）")
            if not store.apply("delete", args.notes[0], now=now):
                raise ValueError("找不到未完成提醒；请先 list 查看 id")
            print(f"已取消提醒：{args.notes[0]}")
        else:
            _create(args.when, args.notes, args.no_pane, now)
    except (ValueError, OSError, OverflowError) as exc:
        print(f"未设提醒：{exc}" if args.when not in ("list", "cancel") else f"操作失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
