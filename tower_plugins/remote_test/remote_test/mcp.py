"""可选 stdio MCP；显式 repo，长期编排器持有任务。"""
import argparse
import itertools
import os
import sys

NAME = 'tower-remote-test-v2'
FIRST = 'REMOTE_TEST_FIRST_LINE'  # 轻外壳（install_shim）换过来时带着的那一行请求
INSTRUCTIONS = ('先 preflight；test 必须显式当前真实 repo，完整分类清单。Windows 关闭/忙/离线就改在 Mac 用 tower-test 跑，已派出的不重跑。'
                'test 返回 id 后使用 result 短轮询；单次调用取消不停止后台。'
                'enable 仅在用户说过「打开分担」后可用，模型不得自行开启；disable 随时可用。')


def create_server():
    from tower_app.mcp_stdio import StdioMCP  # 标准库引擎：每个常驻进程省掉 FastMCP 的约 50MB
    from .orchestrator import Manager
    manager = Manager()
    manager.recover_all()
    server = StdioMCP(NAME, instructions=INSTRUCTIONS)
    register_tools(server, manager)
    return server


def register_tools(server, manager):
    from . import client
    _register_query_tools(server, client)
    _register_run_tools(server, manager, client)
    _register_switch_tools(server)


def _register_query_tools(server, client):
    @server.tool()
    def status() -> dict:
        """查询 Windows 开关、GUI 心跳、预留及在途。"""
        try:
            return {**client.status(), **client.local_identity()}
        except Exception as error:
            return {'ok': False, 'code': getattr(error, 'code', 'offline'), 'reason': str(error), 'ran': False}

    @server.tool()
    def preflight(repo: str, test: str) -> dict:
        """静态分类，不 import/collect；unknown 可保守 remote，light 须批准规则。"""
        from .preflight import inspect
        return inspect(repo, test)


def _register_run_tools(server, manager, client):
    @server.tool()
    def test(repo: str, test: str, sources: list[str] = [], configs: list[str] = [],
             fixtures: list[str] = [], timeout: int = 300, request_id: str = '') -> dict:
        """快速持久化 preparing/id，扫描/预留/上传/执行均后台完成。"""
        return manager.submit(repo, test, sources, configs, fixtures, timeout, request_id or None)

    @server.tool()
    def result(request_id: str, wait: float = 0) -> dict:
        """同一 id 查询；wait 0–5秒，不重派任务。"""
        return manager.result(request_id, wait)

    @server.tool()
    def stop_current_task(reason: str = '') -> dict:
        """关闭 Windows 接单并请求停止，只有 stopped=true 才确认结束。"""
        try:
            value = client.stop(reason)
            return {**value, 'ok': value.get('stopped') is True}
        except Exception as error:
            return {'ok': False, 'code': getattr(error, 'code', 'offline'), 'reason': str(error)}

    @server.tool()
    def actions(limit: int = 10) -> dict:
        """最近停止/运行记录。"""
        return {'actions': client.actions(limit)}


def _register_switch_tools(server):
    @server.tool()
    def enable() -> dict:
        """打开 Windows 分担开关。必须先有用户在对话里说「打开分担」产生的授权，否则被拒。"""
        from . import chat_enable
        return chat_enable.enable()

    @server.tool()
    def disable(reason: str = '') -> dict:
        """关闭 Windows 分担开关并停止在途任务；无需授权，已关闭时幂等。"""
        from . import chat_enable
        return chat_enable.disable(reason)


def main(argv=None):
    argparse.ArgumentParser(description='远程测试公共 MCP；repo 由每次 test 显式传入').parse_args(argv)
    first = os.environ.pop(FIRST, None)
    try:
        server = create_server()
        if first is None:
            server.run(transport='stdio')
        else:
            sys.stdin.reconfigure(encoding='utf-8', errors='replace')
            server.run(transport='stdio', stdin=itertools.chain([first], sys.stdin))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
