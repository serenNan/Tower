"""三合一 MCP 核心壳 tower：提供待办（todo_*）、任务（task_*）、浏览器（browser_control）及各插件通过 mcp.tools 登记的工具。

各插件通过 provides["mcp.tools"] 挂入自己的工具；关掉哪个插件，调用它的工具时返回清楚的「没打开」。
正在跑的旧进程照用；插件文件夹删掉后核心照常启动。"""
import argparse
import functools
import os
import sys

from . import mcp_identity
from .features.web.core import mirror_plugins as plugins
from .mcp_identity import CoreTransport as _CoreTransport, host_pane_id, pane_env, resolve_session
from .mcp_refresh import SelfRefresh


class _CoreService:
    def __init__(self, declared=None):
        self.declared = declared
        self.transport = _CoreTransport()


class _PluginMCPProxy:
    """包住 StdioMCP：插件登记的每个工具调用前先查插件是否开着，关了直接报错「没打开」。"""

    def __init__(self, server, plugin):
        self._server = server
        self._plugin = plugin

    def tool(self, name=None, description=None, meta=None):
        plugin = self._plugin
        inner = self._server.tool(name=name, description=description, meta=meta)

        def decorator(fn):
            @functools.wraps(fn)
            def guarded(*args, **kwargs):
                if not plugins.on(plugin):
                    raise RuntimeError(f"插件「{plugin.name}」没打开")
                return fn(*args, **kwargs)
            return inner(guarded)
        return decorator

    def __getattr__(self, name):
        return getattr(self._server, name)


def create_server(service, todo_resolve, goal_resolve, strict=False):
    """service: 可选会话服务；todo_resolve() -> 会话 id；goal_resolve() -> 任务存储 key。

    strict：换新前的自检用。平时单个插件坏了只少它那几个工具；自检时要照实报错，免得换上去工具凭空少掉。"""
    from .mcp_stdio import StdioMCP

    try:
        started_as = todo_resolve()
    except Exception:  # 握手时拿不到会话 id，只影响待办说明选哪版
        started_as = None
    core_service = service if service is not None else _CoreService()
    server = StdioMCP("tower", instructions="")
    parts = []
    ctx = {"service": service, "todo_resolve": todo_resolve, "goal_resolve": goal_resolve}
    for plugin in plugins.ALL:
        if "mcp.tools" not in plugin.provides:
            continue
        try:
            note = plugins.run(plugin, plugin.provides["mcp.tools"], _PluginMCPProxy(server, plugin), ctx)
        except Exception:  # noqa: BLE001 run 已记，单个插件坏了不能拖累整个 MCP
            if strict:
                raise
            continue
        if isinstance(note, str) and note.strip() and plugins.on(plugin):
            parts.append(note.strip())
    for label, hook, args in (("【待办】", "progress.mcp_instructions", (started_as,)), ("【任务】", "task.mcp_instructions", ())):
        note = plugins.ask(hook, *args, default="", safe=not strict)
        if note:
            parts.append(label + note)
    server.instructions = "\n".join(parts)
    # off=True：关着也登记，重新打开后不用重启会话；关着时调用由各插件自己回「没打开」。
    plugins.ask("browser.add_tools", server, core_service, off=True, safe=not strict)
    plugins.ask("progress.mcp_register", server, todo_resolve, off=True, safe=not strict)
    plugins.ask("task.mcp_register", server, goal_resolve, service, off=True, safe=not strict)
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tower 会话 MCP：核心 + 插件工具（只使用 stdio）")
    parser.add_argument("--session", default=os.environ.get("TOWER_AGENT_SESSION"),
                        help="本 MCP 进程所属的真实 session id，不能用 pane id 替代")
    parser.add_argument("--db", help="消息 SQLite 路径；省略时读取 TOWER_AGENT_MESSAGES_DB 或默认路径")
    args = parser.parse_args(argv)
    from .features.web.core import fail_log
    fail_log.watch("合一服务")  # 宿主是导入 main 来启动的，不走入口块
    refresh = SelfRefresh(lambda what: fail_log.event("自动换新", what))  # 导完再建：它这时记下各文件的样子

    pane_id, parent_pid = pane_env(), os.getppid()  # 占位符不算 pane（agy 不展开 ${VAR}）

    def pane():
        return pane_id or host_pane_id()  # 宿主会剥掉 HERDR_*，调用时再从宿主进程环境补

    transport = mcp_identity.transport()
    fixed = None
    if args.session is not None:  # 显式给了就当场校验，空值直接报错退出
        try:
            fixed = resolve_session(args.session, transport, pane_id, parent_pid=parent_pid)
        except ValueError as error:
            parser.error(str(error))

    def todo_sid():
        if refresh.scratch is not None:  # 自检不去认身份、扫会话；给个假的，后面照走
            return "自检"
        return fixed or mcp_identity.session_of(None, pane(), parent_pid)

    def goal_key():
        p = pane()
        try:
            sid = fixed or mcp_identity.session_of(None, p, parent_pid)
        except ValueError:
            sid = None  # 会话 id 拿不到时仍可凭 pane 对台账线
        return plugins.ask("task.mcp_key", p, sid, off=True)

    # off=True：即使启动时插件关着，也构造好服务供重新打开后直接用；工具调用仍受门卫控制。
    service = plugins.ask("mcp.service", fixed, args.db, refresh.scratch, pane, parent_pid,
                          default=None, off=True)
    if service is None:
        service = _CoreService(fixed)
    try:
        server = create_server(service, todo_sid, goal_key, strict=refresh.scratch is not None)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    server.run(transport="stdio", refresh=refresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
