"""会话互发消息插件的 MCP 入口与口子实现；身份在启动时或首次工具调用时绑定。"""
import argparse
import os
import sys

from tower_app.mcp_identity import (
    HOST_AGENTS,
    RUNTIMES,
    SESSION_ARGS,
    _env_after_argv,
    _is_host,
    _ps_argv,
    _ps_command,
    _ps_env,
    host_pane_id,
    pane_env,
    parent_session_id,
    resolve_session,
)

INSTRUCTIONS = ("用于 Codex/OpenCode 的跨客户端及同客户端通信；Claude 会话之间用原生 SendMessage。"
                "submitted 仅为宿主提交回执，不代表已读或 ACK；unknown 禁止自动重发。")


def create_server(service):
    """使用纯标准库 stdio MCP 引擎，避免每个会话子进程加载 FastMCP/pydantic 占 ~56 MB。"""
    from tower_app.mcp_stdio import StdioMCP

    server = StdioMCP("Tower cross-client messages", instructions=INSTRUCTIONS)
    return add_tools(server, service)


def add_tools(server, service):
    """把消息 + 浏览器工具登记到旧独立 server。"""
    from tower_app.features.web.core import mirror_plugins
    from tower_plugins.messages.tools import delivery_tools, identity_tools, pane_tools

    mirror_plugins.ask("browser.add_tools", server, service, off=True, default=None, safe=True)
    identity_tools(server, service)
    delivery_tools(server, service)
    pane_tools(server, service)
    return server


def register_tools(server, ctx):
    """供三合一 tower MCP 通过 mcp.tools 口子调用：只挂消息与上下级工具，返回 instructions。"""
    from tower_plugins.messages.tools import delivery_tools, identity_tools, pane_tools

    service = ctx.get("service") if isinstance(ctx, dict) else ctx
    if service is None:
        return ""
    identity_tools(server, service)
    delivery_tools(server, service)
    pane_tools(server, service)
    return "【消息】" + INSTRUCTIONS


def make_transport():
    from tower_plugins.messages.transport import Transport

    return Transport()


def build_service(fixed, db, scratch, pane_fn, parent_pid):
    """供 tower MCP 通过 mcp.service 口子构造 MessageService。"""
    from tower_plugins.messages.service import MessageService
    from tower_plugins.messages.store import Store, blank_copy, database_path
    from tower_plugins.messages.transport import Transport

    transport = Transport()
    if scratch is not None:
        target = os.path.join(scratch, "m.sqlite3")
        blank_copy(db or database_path(), target)
        db = target

    def msg_sid():
        return resolve_session(None, transport, pane_fn(), parent_pid=parent_pid)

    return MessageService(fixed, Store(db), transport, msg_sid)


def _resolve_assignee(store, caller_sid, live, value):
    """只认本会话在父子登记里、两端锚点都有效、此刻真实存在且运行时不歧义的孩子 pane。"""
    from tower_plugins.messages.pane_parent_store import invalid_reason

    pane = value.strip() if isinstance(value, str) else ""
    if not pane:
        raise ValueError("子会话 pane 不能为空")
    if not caller_sid:
        raise ValueError("拿不到当前会话 id，不能校验子会话归属")
    if not isinstance(live, list):
        raise ValueError("会话发现不可用，取不到真实子会话的名称和类型")
    panes = [p.get("pane") for p in live if isinstance(p, dict) and p.get("pane")]
    if len(panes) != len(set(panes)):
        raise ValueError("会话发现里有重复 pane，拒绝歧义关联")
    peers = {p["pane"]: p for p in live
             if isinstance(p, dict) and p.get("pane") and p.get("runtime") in RUNTIMES}
    if len([p for p in live if isinstance(p, dict) and p.get("session_id") == caller_sid]) > 1:
        raise ValueError("当前会话对应多个 pane，拒绝歧义关联")
    if pane == caller_sid or pane in {p.get("session_id") for p in live if isinstance(p, dict) and p.get("session_id")}:
        raise ValueError(f"子会话参数须是子 pane，不能是会话 id：{pane}")
    try:
        rows = store.pane_parents()
    except Exception as error:  # noqa: BLE001 登记表读不了不能当没有
        raise ValueError("执行者登记表读不到，先不能关联") from error
    row = next((r for r in rows if r.get("child_pane") == pane), None)
    if row is None:
        raise ValueError(f"子会话 {pane} 未登记在当前会话下，拒绝关联无关会话")
    if row.get("parent_session") != caller_sid:
        raise ValueError(f"子会话 {pane} 不是当前会话的会话")
    reason = invalid_reason(row, peers)
    if reason:
        raise ValueError(f"子会话 {pane} 的登记已失效：{reason}")
    child = peers.get(pane)
    if child is None:
        raise ValueError(f"子会话 {pane} 不在当前发现的真实会话中")
    name = child.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"子会话 {pane} 没有会话名")
    return {"pane": pane, "name": name.strip(), "kind": child["runtime"]}


def assignee_resolver(service=None, session_id=None, session_fn=None):
    """供 goal_mcp / tower_mcp 通过 mcp.assignee_resolver 口子校验子 pane 归属。"""
    from tower_plugins.messages import pane_parents

    def _from_service(svc):
        def resolve(key, value):
            try:
                live = pane_parents.snapshot(svc)
                sid = svc.session_id
            except (ValueError, PermissionError) as error:
                raise ValueError(str(error)) from error
            return _resolve_assignee(svc.store, sid, live, value)
        return resolve

    if service is not None:
        return _from_service(service)

    from tower_plugins.messages.service import MessageService
    from tower_plugins.messages.store import Store
    from tower_plugins.messages.transport import Transport

    def resolve(fallback_key, value):
        explicit = session_id
        if explicit is None and isinstance(fallback_key, str) and fallback_key and not fallback_key.startswith("line-"):
            explicit = fallback_key

        def lazy_sid():
            if session_fn is not None:
                return session_fn()
            return resolve_session(None, Transport(), pane_env() or host_pane_id(), parent_pid=os.getppid())

        svc = MessageService(explicit, Store(), Transport(), lazy_sid)
        return _from_service(svc)(fallback_key, value)

    return resolve


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tower 跨客户端消息 MCP（只使用 stdio）")
    parser.add_argument("--session", default=os.environ.get("TOWER_AGENT_SESSION"),
                        help="本 MCP 进程所属的真实 session id，不能用 pane id 替代")
    parser.add_argument("--db", help="消息 SQLite 路径；省略时读取 TOWER_AGENT_MESSAGES_DB 或默认路径")
    args = parser.parse_args(argv)
    from tower_app.features.web.core import fail_log
    fail_log.watch("消息服务")  # 宿主是导入 main 来启动的，不走入口块
    from tower_plugins.messages.service import MessageService
    from tower_plugins.messages.store import Store
    from tower_plugins.messages.transport import Transport

    transport = Transport()
    pane_id, parent_pid = pane_env(), os.getppid()  # 占位符不算 pane（agy 不展开 ${VAR}）
    session_id = None
    if args.session is not None:  # 显式给了就当场校验，空值直接报错退出。
        try:
            session_id = resolve_session(args.session, transport, pane_id, parent_pid=parent_pid)
        except ValueError as error:
            parser.error(str(error))
    resolver = lambda: resolve_session(  # noqa: E731
        None, transport, pane_id or host_pane_id(), parent_pid=parent_pid)
    try:
        server = create_server(MessageService(session_id, Store(args.db), transport, resolver))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
