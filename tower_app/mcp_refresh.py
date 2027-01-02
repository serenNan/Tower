"""工具程序自动换新：自己的代码改了、稳定了、自检过了，就原地 exec 成新的，会话不用重连。

用法是 StdioMCP.run(refresh=SelfRefresh(log))，目前只有三合一入口 tower_mcp 打开。约 40 个进程常驻，只用标准库。"""
import json
import os
import select
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__)) + os.sep
PLUGINS_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tower_plugins") + os.sep
SELFTEST = "TOWER_MCP_SELFTEST"  # 只给自检子进程：值是它可以随便写的临时目录
IMPORTS = "TOWER_MCP_SELFTEST_IMPORTS"  # 只给自检子进程：旧进程已经用到的模块名
REFRESHED = "TOWER_MCP_REFRESHED"  # 只给换新后的自己：值是换到的版本短码
TIMEOUT = 20
RETRY, PATIENCE = 600, 3  # 机器忙得没验成的，隔这么多秒再试；同一版连着这么多次都没验成，也当它坏
BUSY = ("TimeoutExpired", "BlockingIOError", "MemoryError")  # 自检里报这几样，也是机器忙
CHANGED = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}


def _stat(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _sources():
    """全部源码的指纹。没加载过的也要算：坏的可能正是新添的文件，修它的时候，加载过的一个都没变。"""
    import hashlib
    roots = [ROOT, PLUGINS_ROOT] if os.path.isdir(PLUGINS_ROOT) else [ROOT]
    paths = [os.path.join(folder, name) for base in roots for folder, _, names in os.walk(base) for name in names if name.endswith(".py")]
    return hashlib.sha1(repr([(path, _stat(path)) for path in sorted(paths)]).encode()).hexdigest()


def _command():
    return [sys.executable, *sys.orig_argv[1:]]


def _died(done):
    """退出码加异常名。报错原文可能夹着别的内容，不记。"""
    kind = done.stderr.decode("utf-8", "replace").strip().rpartition("\n")[2].partition(":")[0]
    return f"退出码 {done.returncode}" + (f" {kind}" if kind.replace(".", "_").isidentifier() else "")


def self_test(modules, timeout=TIMEOUT):
    """同样的命令另起一份，当自己刚换新：发通知、握手、取清单、导入 modules。
    返回（没过的原因, 是不是机器忙）；过了原因为空。起不来、没跑完、被系统结束，都说明不了代码坏。"""
    import tempfile
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    payload = "".join(json.dumps(r) + "\n" for r in requests).encode()
    try:
        with tempfile.TemporaryDirectory() as scratch:
            done = subprocess.run(_command(), input=payload, capture_output=True, timeout=timeout,
                                  env={**os.environ, SELFTEST: scratch, IMPORTS: ",".join(modules), REFRESHED: "selftest"})
    except subprocess.TimeoutExpired:
        return f"{timeout} 秒没跑完", True
    except OSError as error:
        return f"起不来 {type(error).__name__}", True
    if done.returncode:
        why = _died(done)
        return why, done.returncode < 0 or why.endswith(BUSY)
    try:
        said = [json.loads(line) for line in done.stdout.splitlines()]
        replies = {r["id"]: r["result"] for r in said if "id" in r}
        ok = CHANGED in said and replies[1]["serverInfo"] and replies[2]["tools"]
    except (ValueError, KeyError, TypeError):
        ok = False
    return "" if ok else "通知、握手应答或工具清单不对", False


class SelfRefresh:
    def __init__(self, log):
        """log(一句话) 记换新结果。要在起任何子进程之前建，这几个标记才不会传下去。"""
        self.log = log
        self.scratch = os.environ.pop(SELFTEST, None)
        self._imports = os.environ.pop(IMPORTS, "")
        self._warned = False
        self._refreshed = os.environ.pop(REFRESHED, None)
        self._interval = float(os.environ.get("TOWER_MCP_REFRESH_INTERVAL") or 60)
        self._settle = float(os.environ.get("TOWER_MCP_REFRESH_SETTLE") or 5)
        self._loaded = {}  # 源码路径 -> 加载时的 (改动时间, 大小)
        self._gone = {}  # 不见了的文件 -> 头一次发现的时间
        self._tried = None  # 没换成的那一版：(改了哪些, 全部源码的指纹)
        self._again = 0  # 那一版什么时候再试
        self._slow = 0  # 那一版因为机器忙，连着几次没验成
        self._next = time.monotonic() + self._interval
        self._track()  # 启动里认身份可能要几秒，已导入的先记下，期间的更新才不会漏

    def notice(self):
        """刚换新过：记一笔，返回要发给会话的通知；平时返回 None。"""
        if not self._refreshed:
            return None
        if self.scratch is None:
            self.log(f"已换新到版本 {self._refreshed}")
        return CHANGED

    def lines(self, fd=0):
        """逐行给出请求。自己读描述符：带缓冲的 sys.stdin 里读到一半的请求，exec 后就丢了。"""
        if self.scratch is not None:
            self._import_used()
        buf = bytearray()
        while True:
            wait = None if buf else self._idle()  # 半条请求在手时绝不换
            if not select.select([fd], [], [], wait)[0]:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            buf += chunk
            if b"\n" not in chunk:
                continue
            *complete, buf = buf.split(b"\n")
            for line in complete:
                yield line.decode("utf-8", "replace")
        if buf:
            yield buf.decode("utf-8", "replace")

    def _idle(self):
        """手上没有请求时调：到点查一次；返回最多能睡几秒（自检子进程永远不查）。"""
        if self.scratch is not None:
            return None
        try:
            self._track()
            if time.monotonic() >= self._next:
                self._next = time.monotonic() + self._check()
        except Exception as error:  # 换新是顺手活，它出错不能带倒服务
            self._next = time.monotonic() + self._interval
            if not self._warned:
                self._warned = True
                self.log(f"换新检查出错（{type(error).__name__}），继续用旧代码")
        return max(0, self._next - time.monotonic())

    def _import_used(self):
        """自检子进程：tools/list 走不到用到才导入的模块，照旧进程的清单补导一遍，坏了就让自检挂掉。
        清单是按导完的先后排的，照着导可能撞上循环导入：没导成的等别的导完再试，一轮毫无进展才算坏。"""
        import importlib
        pending = [name for name in self._imports.split(",") if name]
        while pending:
            failed = []
            for name in pending:
                try:
                    importlib.import_module(name)
                except Exception as error:
                    failed.append(name)
                    reason = error
            if len(failed) == len(pending):
                raise reason
            pending = failed

    def _used(self):
        """本进程已导入、文件还在的模块名；新代码里删掉的不算，否则永远过不了自检。"""
        return [name for name, module in list(sys.modules.items())
                if (name.startswith("tower_app.") or name.startswith("tower_plugins.")) and _stat(getattr(module, "__file__", None) or "")]

    def _track(self):
        """工具里有用到才导入的模块，头一次见到时记下。"""
        for module in list(sys.modules.values()):
            path = getattr(module, "__file__", None)
            if path and (path.startswith(ROOT) or path.startswith(PLUGINS_ROOT)) and path not in self._loaded:
                stat = _stat(path)
                if stat:
                    self._loaded[path] = stat

    def _changed(self):
        now = {path: _stat(path) for path in self._loaded}
        return {path: stat for path, stat in now.items() if stat != self._loaded[path]}

    def _age(self, changed):
        """最近一次改动过了几秒。合并瞬间文件会短暂消失，从发现不见起算；真删掉的过了稳定期照样能换。"""
        now = time.time()
        self._gone = {path: self._gone.get(path, now) for path, stat in changed.items() if stat is None}
        return now - max(stat[0] / 1e9 if stat else self._gone[path] for path, stat in changed.items())

    def _check(self):
        """返回几秒后再查。"""
        changed = self._changed()
        if not changed:
            return self._interval
        wait = self._settle - self._age(changed)
        if wait > 0:
            return min(wait, self._interval)
        version = changed, _sources()
        if version != self._tried or time.monotonic() >= self._again:
            self._upgrade(version)
        return self._interval

    def _upgrade(self, version):
        """换成了就不会回来。"""
        import hashlib
        changed = version[0]
        code = hashlib.sha1(repr(sorted(changed.items())).encode()).hexdigest()[:8]
        why, busy = self_test(self._used())
        if why:
            return self._hold(version, code, why, busy)
        if self._changed() != changed:
            return  # 自检期间又改了，等它稳定
        sys.stdout.flush()
        os.environ[REFRESHED] = code
        try:
            os.execv(sys.executable, _command())  # 进程号和管道不变，宿主无感
        except OSError as error:
            del os.environ[REFRESHED]
            self._hold(version, code, type(error).__name__, False, "换新失败")

    def _hold(self, version, code, why, busy, what="自检没过"):
        """这一版先不换。机器忙的过一阵再试；代码坏的不反复试，等源码再改。"""
        self._slow = (self._slow if version == self._tried else 0) + 1 if busy else 0
        later = 0 < self._slow < PATIENCE
        self._tried, self._again = version, time.monotonic() + RETRY if later else float("inf")
        if not later:
            self.log(f"版本 {code} {what}（{why}），继续用旧代码，源码再改才重试")
        elif self._slow == 1:
            self.log(f"版本 {code} 没验成（{why}），多半是机器忙，先用旧代码，过一阵再试")
