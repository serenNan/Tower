"""Claude 用的跨客户端消息命令行入口：只解析参数并转调 MessageService，不另写业务逻辑。

身份与 MCP 同一套：--session → TOWER_AGENT_SESSION → 父进程 -s → HERDR_PANE_ID，调用时解析。
"""
import argparse
import json
import os
import sys
import uuid

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))  # 仓库根：按文件路径直接跑时用
from tower_app.features.web.core import mirror_plugins


def _key(args):
    return args.key or uuid.uuid4().hex


def _pane_sid(service, pane):
    """把父 pane 换成它当前的 SID；pane 未就绪或不存在时明确报错。"""
    from tower_plugins.messages.pane_parents import snapshot
    sid = next((p.get("session_id") for p in snapshot(service) if p.get("pane") == pane), None)
    if not sid:
        raise ValueError(f"父 pane {pane} 不在当前发现结果中或还没有会话 id")
    return sid


def _discovery_scope(transport):
    """默认 set-pane-parent 的本次登记发现结果，只供随后一次身份解析复用。"""
    seen = {}

    class _Recording:
        def __getattr__(self, name):
            return getattr(transport, name)

        def snapshot(self):
            rows = transport.snapshot()
            seen["rows"] = rows
            return rows

    class _OnceReuse:
        def __getattr__(self, name):
            return getattr(transport, name)

        def snapshot(self):
            if "rows" in seen:
                return seen.pop("rows")
            return transport.snapshot()

    return _Recording(), _OnceReuse()


def _online(service):
    return [{k: a.get(k) for k in ("session_id", "name", "runtime", "pane", "status", "parent")}
            for a in service.list_agents() if a["online"]]


COMMANDS = {
    "send": lambda s, a: s.send_message(a.to, a.text, _key(a)),
    "reply": lambda s, a: s.reply_message(a.message_id, a.text, _key(a)),
    "inbox": lambda s, a: s.get_inbox(limit=a.limit, mark_read=not a.peek,
                                      unread_only=not a.all, include_delivered=a.include_delivered),
    "status": lambda s, a: s.get_message_status(a.message_id),
    "ack": lambda s, a: s.acknowledge_message(a.message_id),
    "list": lambda s, a: _online(s),
    "browser": lambda s, a: mirror_plugins.ask("browser.cli_run", s, a, off=True, default={"ok": False, "error": "内置浏览器插件没装上"}),
    "set-pane-parent": lambda s, a: s.set_pane_parent(
        a.child_pane, None if a.parent_pane is None else _pane_sid(s, a.parent_pane)),
}


def build_parser():
    p = argparse.ArgumentParser(prog="msg.py", description="Tower 跨客户端消息（Claude↔Codex/OpenCode）")
    p.add_argument("--session", default=os.environ.get("TOWER_AGENT_SESSION"),
                   help="显式指定本会话 session id；省略时按父进程或 HERDR_PANE_ID 解析")
    p.add_argument("--db", help="消息 SQLite 路径；省略时读 TOWER_AGENT_MESSAGES_DB 或默认路径")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("send", help="按完整 sid 或唯一别名发送")
    sp.add_argument("to")
    sp.add_argument("text")
    sp.add_argument("--key", help="幂等键；同一业务重试请用同一个，省略则每次新生成")
    sp = sub.add_parser("reply", help="回复收到的消息，沿用线程")
    sp.add_argument("message_id")
    sp.add_argument("text")
    sp.add_argument("--key")
    sp = sub.add_parser("inbox", help="取未读、且未注入终端的消息")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--peek", action="store_true", help="只看不记已读")
    sp.add_argument("--all", action="store_true", help="查全部历史")
    sp.add_argument("--include-delivered", action="store_true", help="连已注入终端的一起取")
    for name in ("status", "ack"):
        sub.add_parser(name).add_argument("message_id")
    sp = sub.add_parser("say", help="直发到对方终端：不入库、无回执，离线即丢")
    sp.add_argument("to", help="herdr pane id 或 agent 名")
    sp.add_argument("text", nargs=argparse.REMAINDER,
                    help='正文；以 - 开头或含空格都照收，多个词按空格拼回一条')
    sub.add_parser("list", help="列在线 agent")
    sp = sub.add_parser("set-pane-parent", help="把子 pane 登记到父下（默认父是自己）")
    sp.add_argument("child_pane")
    sp.add_argument("--parent-pane", help="父 pane；省略时父为本会话")
    mirror_plugins.ask("browser.cli_parser", sub, off=True, default=None, safe=True)
    return p


def main(argv=None, service=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "say":  # 直发不碰会话发现、库和投递桥
        from tower_plugins.messages.say import say
        text = " ".join(args.text).strip()
        if not text:
            parser.error("say 需要正文")
        try:
            return say(args.to, text)
        except ValueError as error:
            print(f"错误：{error}", file=sys.stderr)
            return 2
    if service is None:
        from tower_app.mcp_identity import host_pane_id, pane_env, resolve_session
        from tower_plugins.messages.store import Store
        from tower_plugins.messages.transport import Transport
        from tower_plugins.messages.service import MessageService
        transport = Transport()
        pane, ppid = pane_env(), os.getppid()
        service_transport = resolve_transport = transport
        if args.cmd == "set-pane-parent" and args.parent_pane is None:
            service_transport, resolve_transport = _discovery_scope(transport)
        service = MessageService(
            (args.session or "").strip() or None, Store(args.db), service_transport,
            lambda: resolve_session(
                args.session, resolve_transport,
                None if args.session is not None else (pane or host_pane_id(ppid)),
                parent_pid=ppid,
            ),
        )
    try:
        result = COMMANDS[args.cmd](service, args)
    except (ValueError, PermissionError, RuntimeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if args.cmd == "browser" and not result.get("ok") else 0


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    raise SystemExit(main())
