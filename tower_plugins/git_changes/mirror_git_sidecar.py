"""有界读写的只读 cat-file 侧车；故障杀死回收，由快照层下次重建。"""
import os
import select
import subprocess
import threading
import time

IO_TIMEOUT = 0.75


class Sidecar:
    """一个 worktree 的常驻 `git cat-file --batch`；批量取 HEAD / HEAD ref / index 的 stat。

    只读：只跑 cat-file 查询，不写任何对象。失败即销毁，下次重建（最多一次重试由调用方控制）。
    """

    def __init__(self, root):
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
        self.p = subprocess.Popen(["git", "--no-optional-locks", "cat-file", "--batch"], cwd=root,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env, bufsize=0)
        os.set_blocking(self.p.stdin.fileno(), False)
        os.set_blocking(self.p.stdout.fileno(), False)
        self.lock = threading.Lock()

    def query(self, specs):
        """specs -> {spec: (oid, bytes)}；<oid> 查询返回实际对象 id 与内容，缺失报 'missing'。"""
        deadline = time.monotonic() + IO_TIMEOUT
        if not self.lock.acquire(timeout=IO_TIMEOUT):
            raise OSError("cat-file 查询锁超时")
        try:
            payload = memoryview("".join(f"{s}\n" for s in specs).encode("utf-8", "surrogateescape"))
            while payload:
                self._ready(self.p.stdin, deadline, writing=True)
                try:
                    payload = payload[os.write(self.p.stdin.fileno(), payload):]
                except BlockingIOError:
                    continue
            out, buffer = {}, bytearray()
            for spec in specs:
                while b"\n" not in buffer:
                    buffer.extend(self._read(deadline))
                header, _, rest = buffer.partition(b"\n")
                buffer = bytearray(rest)
                parts = header.split()
                if len(parts) == 2 and parts[1] == b"missing":
                    out[spec] = ("missing", b"")
                    continue
                if len(parts) != 3:
                    raise OSError("cat-file 响应头无效")
                size = int(parts[2])
                if size < 0:
                    raise OSError("cat-file 长度无效")
                while len(buffer) < size + 1:
                    buffer.extend(self._read(deadline))
                if buffer[size] != 10:
                    raise OSError("cat-file 响应结尾无效")
                out[spec] = (parts[0].decode(), bytes(buffer[:size]))
                del buffer[:size + 1]
            return out
        except (OSError, ValueError):
            self.close()
            raise
        finally:
            self.lock.release()

    def _ready(self, pipe, deadline, writing=False):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise OSError("cat-file 查询超时")
        read, write, _ = select.select([] if writing else [pipe], [pipe] if writing else [], [], remaining)
        if not (read or write):
            raise OSError("cat-file 查询超时")

    def _read(self, deadline):
        while True:
            self._ready(self.p.stdout, deadline)
            try:
                chunk = os.read(self.p.stdout.fileno(), 65536)
            except BlockingIOError:
                continue
            if not chunk:
                raise OSError("cat-file 已退出")
            return chunk

    def close(self):
        # 先 kill + wait 再关管道，避免缓冲 flush 或 SIGTERM 无响应再次堵住。
        try:
            if self.p.poll() is None:
                self.p.kill()
            self.p.wait(timeout=0.2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        for pipe in (self.p.stdin, self.p.stdout):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass

    def alive(self):
        return self.p.poll() is None


