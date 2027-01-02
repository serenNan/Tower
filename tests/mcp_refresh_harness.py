"""自动换新测试的公共件：把 tower_app 拷进临时目录起真子进程，改那份拷贝来模拟「代码更新了」。"""
import asyncio
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# 框架版 Python 的启动器会改写 argv[0]，冒充宿主得直接起真正的可执行文件
PYTHON = sys.orig_argv[0] if os.path.isabs(sys.orig_argv[0]) else sys.executable
CHANGED = "notifications/tools/list_changed"

DEMO = '''import os, sys, time
from pathlib import Path
from tower_app.mcp_refresh import SelfRefresh
from tower_app.mcp_stdio import StdioMCP


def note(name, text):
    with Path(os.environ["DEMO_DIR"], name).open("a", encoding="utf-8") as f:
        f.write(text + "\\n")


def main():
    refresh = SelfRefresh(lambda what: note("log", what))
    if refresh.scratch is not None:
        note("selftests", "x")
    server = StdioMCP("demo")

    @server.tool()
    def echo(text: str = "", sleep: float = 0) -> dict:
        time.sleep(sleep)
        return {"text": text, "pid": os.getpid(), "marker": os.environ.get("TOWER_MCP_REFRESHED")}

    @server.tool()
    def lazy() -> dict:
        from tower_app import later  # 用到才导入的模块
        return {"value": later.VALUE}

    # EXTRA
    server.run(refresh=refresh)
    return 0
'''
EXTRA = '''@server.tool()
    def added() -> str:
        return "new"
    # EXTRA'''


def base_env(tmp):
    """从零拼环境：不把真实会话的身份、台账、日志带进子进程。"""
    return {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(tmp), "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "en_US.UTF-8", "TOWER_MCP_REFRESH_INTERVAL": "0.2", "TOWER_MCP_REFRESH_SETTLE": "0.5"}


def command(root, module):
    """宿主起三合一工具用的就是这种 python -c 写法。"""
    return [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(root)!r}); "
                                  f"from tower_app.{module} import main; raise SystemExit(main())"]


class Server:
    def __init__(self, argv, env, **popen):
        self.proc = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, **popen)
        self.replies = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self._id = 1000

    def _read(self):
        for line in self.proc.stdout:
            self.replies.put(json.loads(line))

    def write(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, method, params=None, req_id=None):
        self._id += 1
        msg = {"jsonrpc": "2.0", "id": req_id or self._id, "method": method, "params": params or {}}
        self.write((json.dumps(msg, ensure_ascii=False) + "\n").encode())
        return msg["id"]

    def recv(self, timeout=15):
        return self.replies.get(timeout=timeout)

    def ask(self, method, params=None):
        want = self.send(method, params)
        while True:
            got = self.recv()
            if got.get("id") == want:
                return got["result"]

    def tool(self, name, **args):
        return json.loads(self.ask("tools/call", {"name": name, "arguments": args})["content"][0]["text"])

    def names(self):
        return [t["name"] for t in self.ask("tools/list")["tools"]]

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
        finally:
            self.proc.stdout.close()
            self.proc.stderr.close()


class Copy:
    """临时目录里的一份 tower_app；full=False 只带引擎、换新和一个最小服务。"""

    def __init__(self, case, full=False):
        self.tmp = Path(case.enterContext(tempfile.TemporaryDirectory())).resolve()
        package = self.tmp / "tower_app"
        if full:
            shutil.copytree(REPO / "tower_app", package, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(REPO / "tower_plugins", self.tmp / "tower_plugins", ignore=shutil.ignore_patterns("__pycache__"))
        else:
            package.mkdir()
            for name in ("__init__.py", "mcp_stdio.py", "mcp_refresh.py"):
                shutil.copy(REPO / "tower_app" / name, package / name)
            (package / "demo.py").write_text(DEMO, encoding="utf-8")
            (package / "later.py").write_text('VALUE = "old"\n', encoding="utf-8")
        self.package, self.case = package, case

    def edit(self, name, old, new):
        path = self.package / name
        text = path.read_text(encoding="utf-8")
        self.case.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def lines(self, name):
        try:
            return (self.tmp / name).read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []

    def wait_for(self, name, text, timeout=15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if any(text in line for line in self.lines(name)):
                return
            time.sleep(0.05)
        self.case.fail(f"{name} 里一直没出现 {text}: {self.lines(name)}")


def add_probe(package):
    """给真正的三合一入口加一个工具，当作「代码更新了」。"""
    path = package.parent / "tower_plugins/task_list/goal_mcp.py"
    head = "def add_tools(server, resolve, assignee_resolve=None):"
    text = path.read_text(encoding="utf-8")
    assert head in text
    path.write_text(text.replace(head, head + "\n    server.tool(name='probe_pid')(lambda: os.getpid())", 1),
                    encoding="utf-8")


async def official_client(root, env):
    """用官方 MCP 客户端连：握手声明了清单会变、改代码后收到通知、再取清单有新工具。"""
    from mcp import ClientSession, StdioServerParameters, types
    from mcp.client.stdio import stdio_client
    changed = asyncio.Event()

    async def on_message(message):
        if isinstance(getattr(message, "root", None), types.ToolListChangedNotification):
            changed.set()

    argv = command(root, "tower_mcp")
    params = StdioServerParameters(command=argv[0], args=argv[1:], env=env)
    async with stdio_client(params) as (read, write), \
            ClientSession(read, write, message_handler=on_message) as session:
        hello = await session.initialize()
        assert hello.capabilities.tools.listChanged is True
        assert "probe_pid" not in [t.name for t in (await session.list_tools()).tools]
        add_probe(root / "tower_app")
        await asyncio.wait_for(changed.wait(), 40)
        assert "probe_pid" in [t.name for t in (await session.list_tools()).tools]


if __name__ == "__main__":
    asyncio.run(official_client(Path(sys.argv[1]), json.loads(sys.argv[2])))
    print("ok")
